import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase, mock

from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("enrich_release_notes", ROOT / "scripts/enrich_release_notes.py")
assert spec and spec.loader
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

REPO = "acme/widget"
LINK = notes.pull_link(REPO)
SHA = "a" * 40
MARKER = notes.release_marker(SHA)
VERSION_TRIPLE = re.compile(r"\d+\.\d+\.\d+")
OLDER = "# Changelog\n\n## [1.1.0](https://github.com/acme/widget/compare/v1.0.0...v1.1.0) (2026-11-07)\n\n* old entry\n"
OLDER_SECTION = "## [1.1.0](https://github.com/acme/widget/compare/v1.0.0...v1.1.0) (2026-11-07)\n\n* old entry\n"

# Names of the Release Please path, removed in ci-kit 5.0.0.
REMOVED_NAMES = (
    "BLOCK_START", "BLOCK_END", "LEGACY_MARKER_PATTERN", "LEGACY_RICH_HEADINGS", "SAFE_PATH_PATTERN",
    "RELEASE_COMMIT", "PENDING_LABEL", "RELEASE_BRANCH_PREFIX", "DEFAULT_SECTION_TYPES", "_section_types",
    "_section_key", "ReleasePleaseNotes", "_strip_legacy", "parse_release_please_notes", "build_entries",
    "write_top_section", "render_changelog", "_heading_line", "replace_body_notes", "component_blocks",
    "release_body_components", "replace_component_notes", "_safe_relative_path", "_load_json_object",
    "ReleaseTarget", "discover_targets", "discover_release_targets", "discover_changelog_paths",
    "source_pr_numbers", "_run_git", "hidden_commits", "_validated_pull_request", "_pending_release_pr",
    "_write_outputs", "prepare_release_enrichment", "sync_component_releases",
)


def row(
    pr: int | None,
    subject: str,
    *,
    type: str | None = None,
    scope: str | None = None,
    breaking: bool = False,
    notes: tuple[str, ...] = (),
) -> dict:
    """One commit in the release engine's shape."""
    return {
        "sha": f"{pr or 0:040x}",
        "subject": subject,
        "type": type,
        "scope": scope,
        "breaking": breaking,
        "breaking_notes": list(notes),
        "pr": pr,
    }


def render(rows: list[dict], sources: dict[int, dict]) -> str:
    return notes.render_release(
        repository=REPO, version="1.2.0", previous_tag="v1.1.0", date="2026-12-15",
        commits=rows, sources=sources, source_sha=SHA,
    )[1]


def released(rows: list[dict], sources: dict[int, dict[str, Any]]) -> tuple[str, str, str]:
    """Return (heading, notes, changelog) after writing the release on top of one older version."""
    heading, rendered = notes.render_release(
        repository=REPO, version="1.2.0", previous_tag="v1.1.0", date="2026-12-15",
        commits=rows, sources=sources, source_sha=SHA,
    )
    return heading, rendered, notes.write_release_section(OLDER, heading, rendered)


class SectionTests(TestCase):
    def test_published_sections_and_aliases(self):
        sections = notes.extract_rich_sections(
            "## Summary\nreview only\n## Release note\nYou can now X.\n## Release notes\nAlso Z.\n"
            "## Breaking change\nRemove Y.\n## Usage example\n```yaml\na: 1\n```\n## Checklist\n- [ ] x\n"
        )
        self.assertEqual(
            sections,
            {"release note": "You can now X.\n\nAlso Z.", "migration": "Remove Y.", "usage example": "```yaml\na: 1\n```"},
        )

    def test_regression_legacy_plural_release_notes_heading_is_published(self):
        # Regression guard for #567: PR templates from before v4.3.0 still ask for `## Release notes`.
        self.assertEqual(
            notes.extract_rich_sections("## Description\nreview only\n## Release notes\nYou can now X.\n"),
            {"release note": "You can now X."},
        )
        self.assertEqual(
            notes.extract_rich_sections("## Release notes\nLegacy.\n## Release note\nCurrent.\n"),
            {"release note": "Legacy.\n\nCurrent."},
        )
        self.assertEqual(notes.extract_rich_sections("## Release notes\nfirst\n## Release notes\nduplicate\n"), {"release note": "first"})
        self.assertEqual(
            notes.extract_rich_sections("## Highlight\nBold.\n## Release notes\nPlural.\n"),
            {"highlight": "Bold.", "release note": "Plural."},
        )

    def test_migration_and_breaking_change_headings_are_both_kept(self):
        sections = notes.extract_rich_sections("## Migration\nStep one.\n## Breaking changes\nStep two.\n")
        self.assertEqual(sections["migration"], "Step one.\n\nStep two.")

    def test_extracts_sections_and_preserves_java_fence(self):
        body = "## Description\r\ninternal\r\n## Usage example\r\n```java\r\nVerifier.verify();\r\n```\r\n## Migration\r\n<!-- guidance -->\r\n"
        sections = notes.extract_rich_sections(body)
        self.assertIn("```java\nVerifier.verify();\n```", sections["usage example"])
        self.assertNotIn("migration", sections)

    def test_trailing_whitespace_is_dropped_so_the_changelog_passes_diff_check(self):
        body = "## Release note\nBefore:  \n```text\nArchitectureRunner - \t\n```\n"
        self.assertEqual(notes.extract_rich_sections(body)["release note"], "Before:\n```text\nArchitectureRunner -\n```")
        heading, rendered = notes.render_release(
            repository=REPO, version="1.2.0", previous_tag="v1.1.0", date="2026-12-15",
            commits=[row(7, "feat(x): report (#7)", type="feat", scope="x")],
            sources={7: {"title": "feat(x): report", "body": body}}, source_sha=SHA,
        )
        updated = notes.write_release_section(OLDER, heading, rendered)
        self.assertEqual([line for line in updated.splitlines() if line != line.rstrip()], [])

    def test_comments_and_unknown_or_duplicate_headings_are_ignored(self):
        body = "## Highlight\n<!-- only guidance -->\n## Highlight\nsecond\n## Other\nno\n"
        self.assertEqual(notes.extract_rich_sections(body), {})

    def test_headings_inside_fences_are_not_sections_or_versions(self):
        body = "## Usage example\n```java\n## Migration\n```\nAfter\n"
        self.assertIn("```java\n## Migration\n```\nAfter", notes.extract_rich_sections(body)["usage example"])
        self.assertNotIn("migration", notes.extract_rich_sections(body))
        text = "## 1.0.0\n```md\n## fake\n```\n### Features\n- x\n## 0.9.0\n"
        self.assertEqual(len(notes._version_ranges(text)), 2)

    def test_nested_fences_require_matching_outer_length(self):
        body = "## Usage example\n````markdown\n```java\n## Migration\n```\n````\n## Migration\nApply it.\n"
        sections = notes.extract_rich_sections(body)
        self.assertIn("usage example", sections)
        self.assertIn("migration", sections)
        text = "## 1.0.0\n````md\n## fake\n```\n````\n## 0.9.0\n"
        self.assertEqual(len(notes._version_ranges(text)), 2)

    def test_untouched_pull_request_template_contributes_no_release_notes(self):
        template = (ROOT / "modules/core/template/.github/pull_request_template.md.jinja").read_text(encoding="utf-8")
        body = Environment(undefined=StrictUndefined).from_string(template).render()
        for heading in ("Release note", "Usage example", "Migration", "Description"):
            self.assertIn(f"## {heading}\n", body)
        self.assertLess(body.index("## Release note"), body.index("## Description"))
        self.assertEqual(notes.extract_rich_sections(body), {})
        # Regression guard: the reviewer sections must never leak into release notes.
        filled = body.replace("## Migration\n", "## Migration\nUpgrade steps.\n")
        migration = notes.extract_rich_sections(filled)["migration"]
        self.assertTrue(migration.startswith("Upgrade steps."))
        for leaked in ("Checklist", "[ ]", "For reviewers"):
            self.assertNotIn(leaked, migration)
        self.assertEqual(notes._neutralize(migration), "Upgrade steps.")


class RenovateTests(TestCase):
    def test_linked_change_cells_and_extra_columns(self):
        body = (
            "| Package | Change | [Age](https://x) |\n|---|---|---|\n"
            "| [renovate](https://renovatebot.com) ([source](https://x)) "
            "| [`44.190.2` → `44.192.2`](https://octochangelog.com/x) | ![age](https://x) |\n"
        )
        self.assertEqual(notes.renovate_rows(body), [("renovate", "44.190.2", "44.192.2")])

    def test_grouped_table_keeps_digest_rows_and_ignores_later_tables(self):
        body = (
            "| Package | Update | Change |\n|---|---|---|\n"
            "| [selenium/hub](https://x) | minor | `4.50.0-20261010` → `4.51.0-20261010` |\n"
            "| [selenium/standalone-chromium](https://x) | digest | `2bc5a3e` → `ba9dde7` |\n"
            "| [selenium/hub](https://x) | minor | `4.50.0-20261010` → `4.51.0-20261010` |\n\n"
            "| Components | Package | Change |\n|---|---|---|\n| x | other | `1.0.0` → `2.0.0` |\n"
        )
        self.assertEqual(
            notes.renovate_rows(body),
            [
                ("selenium/hub", "4.50.0-20261010", "4.51.0-20261010"),
                ("selenium/standalone-chromium", "2bc5a3e", "ba9dde7"),
            ],
        )

    def test_hostile_cells_are_rejected_and_rows_are_capped(self):
        hostile = (
            "| Package | Change |\n|---|---|\n"
            "| <script>x</script> | `1.0.0` → `2.0.0` |\n"
            "| ok | `1.0.0` → `<img src=x>` |\n"
            "| [x](y) | not a change |\n"
        )
        self.assertEqual(notes.renovate_rows(hostile), [])
        many = "| Package | Change |\n|---|---|\n" + "".join(
            f"| pkg{index} | `1.0.{index}` → `1.0.{index + 1}` |\n" for index in range(80)
        )
        self.assertEqual(len(notes.renovate_rows(many)), notes.MAX_TABLE_ROWS)

    def _entry(self, number: int, title: str, body: str = "", merged_at: str = "") -> Any:
        return notes.make_entry(number, {"title": title, "body": body, "merged_at": merged_at})

    def test_from_is_the_earliest_and_to_the_latest_bump(self):
        table = "| Package | Change |\n|---|---|\n| [q4j](https://x) | `{old}` → `{new}` |\n"
        entries = [
            self._entry(26, "fix(deps): update q4j to v0.12.2", table.format(old="0.12.1", new="0.12.2"), "2026-11-03"),
            self._entry(18, "fix(deps): update q4j to v0.10.0", table.format(old="0.9.0", new="0.10.0"), "2026-11-01"),
            self._entry(21, "fix(deps): update q4j to v0.11.0", table.format(old="0.10.0", new="0.11.0"), "2026-11-02"),
        ]
        lines, rest = notes.dependency_lines(entries, lambda number: f"#{number}")
        self.assertEqual(rest, [])
        self.assertEqual(lines, ["- q4j 0.9.0 → 0.12.2 (#18, #21, #26)"])

    def test_digest_update_folds_into_the_version_bump_of_the_same_image(self):
        entries = [
            self._entry(
                767, "deps(docker-compose): update mongo:9.0.2 docker digest to f5c6240",
                "| Package | Update | Change |\n|---|---|---|\n| [mongo](https://x) | digest | `bac22ea` → `f5c6240` |\n",
            ),
            self._entry(
                768, "deps(docker-compose): update mongo docker tag to v9.0.4",
                "| Package | Update | Change |\n|---|---|---|\n| [mongo](https://x) | patch | `9.0.2` → `9.0.4` |\n",
            ),
        ]
        lines, _ = notes.dependency_lines(entries, lambda number: f"#{number}")
        self.assertEqual(lines, ["- mongo 9.0.2 → 9.0.4 (#767, #768)"])

    def test_digest_only_update_keeps_the_digests(self):
        entry = self._entry(
            9, "deps(github-actions): update actions/checkout digest to 33d7b85",
            "| Package | Change |\n|---|---|\n| actions/checkout | `9b32540` → `33d7b85` |\n",
        )
        self.assertEqual(
            notes.dependency_lines([entry], lambda number: f"#{number}")[0],
            ["- actions/checkout 9b32540 → 33d7b85 (#9)"],
        )

    def test_major_bumps_are_flagged(self):
        table = "| Package | Change |\n|---|---|\n| [{name}](https://x) | `{old}` → `{new}` |\n"
        entries = [
            self._entry(27, "deps(gradle): update io.github.classgraph:classgraph to v5",
                        table.format(name="io.github.classgraph:classgraph", old="4.8.199", new="5.0.2")),
            self._entry(28, "deps(github-actions): update actions/setup-java action to v6",
                        table.format(name="actions/setup-java", old="v5.2.0", new="v6.0.0")),
            self._entry(29, "deps(deps): update python to 3.15", table.format(name="python", old="3.14", new="3.15")),
            self._entry(30, "deps: update q4j to v0.12.0", table.format(name="q4j", old="0.9.0", new="0.12.0")),
        ]
        lines, _ = notes.dependency_lines(entries, lambda number: f"#{number}")
        self.assertEqual(lines, [
            "- actions/setup-java v5.2.0 → v6.0.0 · major (#28)",
            "- io.github.classgraph:classgraph 4.8.199 → 5.0.2 · major (#27)",
            "- python 3.14 → 3.15 (#29)",
            "- q4j 0.9.0 → 0.12.0 (#30)",
        ])

    def test_internal_list_joins_packages_with_a_shared_prefix_and_the_same_change(self):
        table = "| Package | Change |\n|---|---|\n" + "".join(
            f"| {name} | `{old}` → `{new}` |\n" for name, old, new in (
                ("selenium/hub", "4.50.0", "4.51.0"), ("selenium/node-docker", "4.50.0", "4.51.0"),
                ("selenium/standalone-chromium", "2bc5a3e", "ba9dde7"), ("gradle", "9.8.1", "9.8.2"),
                ("maven", "9.8.1", "9.8.2"),
            )
        )
        entry = self._entry(761, "deps(docker-compose): update selenium grid images", table)
        compact, _ = notes.dependency_lines([entry], lambda number: f"#{number}", compact=True)
        self.assertEqual(compact, [
            "- gradle 9.8.1 → 9.8.2 (#761)",
            "- maven 9.8.1 → 9.8.2 (#761)",
            "- selenium/hub, selenium/node-docker 4.50.0 → 4.51.0 (#761)",
            "- selenium/standalone-chromium 2bc5a3e → ba9dde7 (#761)",
        ])
        visible, _ = notes.dependency_lines([entry], lambda number: f"#{number}")
        self.assertEqual(len(visible), 5)

    def test_long_reference_lists_become_a_count_and_endpoints(self):
        link = lambda number: f"#{number}"
        self.assertEqual(notes.ref_summary([1, 2, 4, 5, 9], link), "#1, #2, #4, #5, #9")
        self.assertEqual(notes.ref_summary([9, 1, 2, 4, 5, 7], link), "6 PRs, #1–#9")

    def test_title_without_table_and_grouped_title_without_table(self):
        lines, rest = notes.dependency_lines(
            [
                self._entry(5, "deps(uv): update uv to v0.13.7"),
                self._entry(6, "deps(github-actions): update github actions non-major updates"),
            ],
            lambda number: f"#{number}",
        )
        self.assertEqual(lines, ["- uv → v0.13.7 (#5)"])
        self.assertEqual([entry.number for entry in rest], [6])


class RenderTests(TestCase):
    def test_old_prs_without_new_sections_render_from_their_titles(self):
        rendered = render([
            row(3, "feat(core): add x (#3)", type="feat", scope="core"),
            row(4, "fix: fix y (#4)", type="fix"),
        ], {
            3: {"title": "feat(core): add x", "body": "## Summary\nLong reviewer text.\n## Test plan\n- ran"},
            4: {"title": "fix: fix y", "body": ""},
        })
        self.assertIn(f"### ✨ New\n\n- **core:** add x ({LINK(3)})", rendered)
        self.assertIn(f"### 🐛 Fixed\n\n- fix y ({LINK(4)})", rendered)
        self.assertNotIn("reviewer", rendered)

    def test_release_note_then_highlight_then_title(self):
        rendered = render([
            row(1, "feat(a): a (#1)", type="feat", scope="a"),
            row(2, "feat(b): b (#2)", type="feat", scope="b"),
            row(3, "feat(c): c (#3)", type="feat", scope="c"),
        ], {
            1: {"title": "feat(a): a", "body": "## Release note\nNew text.\n## Highlight\nOld text."},
            2: {"title": "feat(b): b", "body": "## Highlight\n**Bold** legacy\nhighlight."},
            3: {"title": "feat(c): c", "body": ""},
        })
        self.assertIn(f"- **a:** a — New text. ({LINK(1)})", rendered)
        self.assertNotIn("Old text", rendered)
        self.assertIn(f"- **b:** b — **Bold** legacy highlight. ({LINK(2)})", rendered)
        self.assertIn(f"- **c:** c ({LINK(3)})", rendered)

    def test_usage_example_renders_as_an_indented_block_under_its_bullet(self):
        rendered = render([row(1, "feat(a): a (#1)", type="feat", scope="a")],
                          {1: {"title": "feat(a): a", "body": "## Usage example\n```yaml\n- uses: x\n```"}})
        self.assertIn(f"- **a:** a ({LINK(1)})\n  ```yaml\n  - uses: x\n  ```", rendered)

    def test_glance_line_omits_zero_parts_and_follows_the_marker(self):
        rendered = render([
            row(1, "feat: a (#1)", type="feat"),
            row(2, "deps(npm): update x to v2 (#2)", type="deps", scope="npm"),
        ], {1: {"title": "feat: a"}, 2: {"title": "deps(npm): update x to v2"}})
        self.assertTrue(rendered.startswith(MARKER + "\n**At a glance:** 1 new · 1 internal\n"))

    def test_internal_label_demotes_a_fix_and_security_updates_are_fixed(self):
        rendered = render([
            row(1, "fix(rollout): retry (#1)", type="fix", scope="rollout"),
            row(2, "fix(deps): update lib to v1.2.4 [security] (#2)", type="fix", scope="deps"),
        ], {
            1: {"title": "fix(rollout): retry", "labels": [{"name": "release-notes: internal"}]},
            2: {"title": "fix(deps): update lib to v1.2.4 [security]",
                "body": "| Package | Change |\n|---|---|\n| lib | `1.2.3` → `1.2.4` |\n"},
        })
        fixed = rendered[rendered.index("### 🐛 Fixed"):rendered.index("<details>")]
        self.assertIn("- lib 1.2.3 → 1.2.4", fixed)
        self.assertNotIn("retry", fixed)
        self.assertIn("**rollout:** retry", rendered[rendered.index("<details>"):])

    def test_dependency_pr_with_an_authored_note_is_not_grouped_away(self):
        rendered = render([row(1, "fix(deps): update lib to v2 (#1)", type="fix", scope="deps")], {1: {
            "title": "fix(deps): update lib to v2",
            "body": "## Release note\nLib 2 fixes the crash on start.\n| Package | Change |\n|---|---|\n| lib | `1.0.0` → `2.0.0` |\n",
        }})
        self.assertIn("Lib 2 fixes the crash on start.", rendered)

    def test_breaking_pr_is_not_repeated_and_migration_replaces_the_footer(self):
        rendered = render([
            row(8, "feat!: replace the gate (#8)", type="feat", breaking=True, notes=("the old API is removed",)),
            row(9, "feat(api)!: drop v1 endpoints (#9)", type="feat", scope="api", breaking=True,
                notes=("drop v1 endpoints",)),
        ], {
            8: {"title": "feat!: replace the gate", "body": "## Migration\n1. Run the update.\n2. Apply the plugin."},
            9: {"title": "feat(api)!: drop v1 endpoints", "body": ""},
        })
        self.assertEqual(rendered.count(f"({LINK(8)})"), 1)
        self.assertEqual(rendered.count(f"({LINK(9)})"), 1)
        self.assertNotIn("### ✨ New", rendered)
        self.assertIn("> [!WARNING]\n> replace the gate", rendered)
        self.assertIn("> 1. Run the update.\n> 2. Apply the plugin.", rendered)
        self.assertNotIn("the old API is removed", rendered)
        self.assertIn("**At a glance:** ⚠️ 2 breaking", rendered)

    def test_breaking_footer_without_migration_is_kept(self):
        rendered = render([
            row(8, "feat!: replace the gate (#8)", type="feat", breaking=True, notes=("the old API is removed",)),
        ], {8: {"title": "feat!: replace the gate", "body": ""}})
        self.assertIn("> replace the gate", rendered)
        self.assertIn("> the old API is removed", rendered)

    def test_unattributed_lines_stay_visible(self):
        rendered = render([
            row(None, "feat: direct push without a PR", type="feat"),
            row(None, "something nobody typed", type=None),
            row(None, "feat!: drop one", type="feat", breaking=True, notes=("footer one",)),
            row(None, "feat!: drop two", type="feat", breaking=True, notes=("footer two",)),
        ], {})
        self.assertIn("### ✨ New\n\n- direct push without a PR", rendered)
        self.assertNotIn("/commit/", rendered)
        self.assertIn("- something nobody typed", rendered)
        self.assertIn("> footer one", rendered)
        self.assertIn("> footer two", rendered)

    def test_regression_internal_type_prs_keep_their_sections_and_breaking_ones_are_shown(self):
        rendered = render([
            row(1, "feat: a (#1)", type="feat"),
            row(2, "build(gradle): require JDK 21 (#2)", type="build", scope="gradle"),
            row(3, "ci!: drop the old runner label (#3)", type="ci", breaking=True),
        ], {
            1: {"title": "feat: a"},
            2: {"title": "build(gradle): require JDK 21", "body": "## Migration\nInstall JDK 21."},
            3: {"title": "ci!: drop the old runner label", "body": "## Migration\nRelabel your runners.\n## Release note\nRunners move."},
        })
        breaking = rendered[rendered.index("### ⚠️ Breaking changes"):rendered.index("### ✨ New")]
        self.assertIn("> drop the old runner label — Runners move.", breaking)
        self.assertIn("> Relabel your runners.", breaking)
        internal = rendered[rendered.index("<details>"):]
        self.assertIn("Install JDK 21.", internal)
        self.assertEqual(rendered.count(LINK(3)), 1)

    def test_identical_subjects_merge_and_refs_compress(self):
        numbers = (4, 5, 6, 7, 9)
        rendered = render(
            [row(number, f"chore(template): update shared project template (#{number})", type="chore", scope="template")
             for number in numbers],
            {number: {"title": "chore(template): update shared project template"} for number in numbers},
        )
        self.assertIn(f"- **template:** update shared project template ({LINK(4)}–{LINK(7)}, {LINK(9)})", rendered)
        self.assertEqual(notes.compress_refs([1, 2, 4, 5, 6, 9], str), "1, 2, 4–6, 9")

    def test_untrusted_titles_are_escaped(self):
        rendered = render([row(1, "feat: a (#1)", type="feat")],
                          {1: {"title": "feat: drop List<String>\n  support <details><summary>x: 9.9.9</summary>"}})
        self.assertIn("drop List&lt;String&gt; support &lt;details&gt;&lt;summary&gt;", rendered)
        self.assertNotIn("<details><summary>x", rendered)

    def test_regression_an_oversized_internal_list_is_cut_from_the_end_but_keeps_authored_text(self):
        entries = [notes.Entry(number, "chore", "area", f"maintenance task number {number:04d} " + "x" * 80)
                   for number in range(1, 1000, 2)]
        entries.append(notes.Entry(2000, "feat", "core", "the visible change"))
        authored = notes.Entry(3000, "ci", "build", "move to JDK 21", sections={"migration": "Install JDK 21 locally."})
        entries.append(authored)
        rendered = notes.render_notes(entries, [], LINK)
        self.assertLessEqual(len(rendered), notes.MAX_NOTES_LENGTH)
        self.assertIn("- **core:** the visible change", rendered)
        self.assertIn("Install JDK 21 locally.", rendered)
        self.assertIn("Internal changes (501 PRs)</summary>", rendered)
        self.assertIn("maintenance task number 0001", rendered)
        self.assertNotIn("maintenance task number 0999", rendered)
        kept = rendered.count("maintenance task number")
        self.assertRegex(rendered, rf"- … and {500 - kept} more; see the compare link in the heading\n\n</details>$")

    def test_internal_only_release_renders_one_collapsed_block(self):
        rendered = render([row(2, "deps(npm): update x to v2 (#2)", type="deps", scope="npm")],
                          {2: {"title": "deps(npm): update x to v2"}})
        self.assertNotIn("###", rendered)
        self.assertIn("<details><summary>Internal changes (1 PR)</summary>", rendered)


class RegressionTests(TestCase):
    """Regression guards for the failure modes the release-notes redesign must not repeat."""

    def test_regression_fork_contributed_prs_render_from_their_title(self):
        # --render-release looks its source PRs up this way; a fork's head must not drop the PR's title.
        for head in ({"repo": {"full_name": "fork/widget"}, "ref": "main"}, {"repo": None, "ref": "x"}):
            source = {"number": 7, "title": "feat(ui): contributed by a fork", "body": "", "labels": [],
                      "state": "closed", "merged_at": "2026-12-01T00:00:00Z",
                      "base": {"repo": {"full_name": REPO}}, "head": head}
            with self.subTest(head=head), redirect_stdout(StringIO()) as out, \
                    mock.patch.object(notes, "_gh_json", return_value=source):
                sources = notes._source_prs(REPO, [7], strict=False, retryable_fails=True)
            self.assertEqual(sources[7]["title"], "feat(ui): contributed by a fork")
            self.assertIn("source PR 7 came from a fork; rendering it from its title and body", out.getvalue())

    def test_regression_unicode_line_separators_cannot_forge_a_version_heading(self):
        forged = "feat(api): add thing\u2028## 9.9.9 forged"
        heading, rendered, updated = released(
            [row(5, forged + " (#5)", type="feat", scope="api"), row(6, "feat: other (#6)", type="feat")],
            {5: {"title": forged}, 6: {"title": "feat: other"}},
        )
        self.assertIn("**At a glance:** 2 new", rendered)
        self.assertIn(LINK(6), rendered)
        self.assertEqual([line for line in updated.split("\n") if line.startswith("## ")],
                         [heading, OLDER_SECTION.split("\n", 1)[0]])
        for separator in "\u2028\u2029\x85\x0b\x0c\x1c\x1d\x1e":
            self.assertNotIn(separator, rendered)
        self.assertEqual(len(notes._version_ranges(updated)), 2)
        _, _, updated = released(
            [row(7, "feat!: x (#7)", type="feat", breaking=True, notes=("removed\u2028## 8.8.8 forged",))],
            {7: {"title": "feat!: x"}},
        )
        self.assertEqual(len(notes._version_ranges(updated)), 2)
        self.assertNotIn("\n## 8.8.8", updated)

    def test_regression_author_html_cannot_hide_the_rest_of_the_notes(self):
        rendered = render([row(1, "feat(a): a (#1)", type="feat", scope="a"), row(2, "feat(b): the next entry (#2)", type="feat", scope="b")], {
            1: {"title": "feat(a): a\rcarriage", "body": (
                "## Release note\nUse <b>bold</b> and `List<String>` here.\r\n"
                "## Migration\n<!-- guidance that lost its end\nStep after the comment.\n"
                "```xml\n<!-- kept in code -->\n<!-- open in code\n```"
            )},
            2: {"title": "feat(b): the next entry"},
        })
        self.assertNotIn("\r", rendered)
        self.assertIn("a carriage", rendered)
        self.assertIn("Use &lt;b>bold&lt;/b> and `List<String>` here.", rendered)
        self.assertIn("&lt;!-- guidance that lost its end", rendered)
        self.assertIn("Step after the comment.", rendered)
        self.assertIn("<!-- kept in code -->", rendered)
        self.assertIn(LINK(2), rendered)
        comments = [line for line in rendered.split("\n") if "<!--" in line]
        self.assertEqual(comments, [MARKER, "  > <!-- kept in code -->"])
        self.assertIn("&lt;!-- open in code", rendered)

    def test_regression_an_unterminated_fence_in_a_footer_is_read_as_text(self):
        _, rendered, updated = released([
            row(7, "feat!: x (#7)", type="feat", breaking=True, notes=("run this:\n```sh",)),
            row(8, "feat: y (#8)", type="feat"),
        ], {7: {"title": "feat!: x"}, 8: {"title": "feat: y"}})
        self.assertIn(LINK(8), rendered)
        self.assertIn("run this:", rendered)
        self.assertTrue(updated.endswith(OLDER_SECTION))
        self.assertEqual(len(notes._version_ranges(updated)), 2)

    def test_regression_migration_and_release_note_text_is_never_lost(self):
        hostile = (
            "Step 1: run it.\n\n---\n\n<details><summary>widget: 9.9.9</summary>\nhidden?\n</details>\n\n"
            "```md\n## not a version\n<!-- kept in code -->\n```\n<!-- authoring comment -->\nLast line."
        )
        cases = {
            "feat with migration": (row(1, "feat(a): add (#1)", type="feat", scope="a"),
                                    {"title": "feat(a): add", "body": "## Migration\n" + hostile}),
            "breaking": (row(1, "feat(a)!: remove (#1)", type="feat", scope="a", breaking=True),
                         {"title": "feat(a)!: remove", "body": "## Breaking change\n" + hostile}),
            "internal with migration": (row(1, "chore(a): move (#1)", type="chore", scope="a"),
                                        {"title": "chore(a): move", "body": "## Migration\n" + hostile}),
            "internal label": (row(1, "fix(a): fix (#1)", type="fix", scope="a"), {
                "title": "fix(a): fix", "labels": ["release-notes: internal"], "body": "## Migration\n" + hostile,
            }),
            "release note": (row(1, "feat(a): add (#1)", type="feat", scope="a"),
                             {"title": "feat(a): add", "body": "## Release note\n" + hostile}),
        }
        for name, (commit, source) in cases.items():
            with self.subTest(name):
                heading, rendered, updated = released([commit], {1: source})
                for words in ("Step 1: run it.", "hidden?", "## not a version", "Last line.", "widget: 9.9.9"):
                    self.assertIn(words, rendered)
                self.assertNotIn("authoring comment", rendered)
                self.assertNotIn("<details><summary>widget", rendered)
                self.assertEqual(len(notes._version_ranges(updated)), 2)
                self.assertEqual(notes.write_release_section(updated, heading, rendered), updated)

    def test_regression_summary_text_never_contains_a_version_triple(self):
        for count in (0, 1, 2, 3, 12, 123, 999_999):
            entries = [notes.Entry(number, "chore", None, "x.1.2.3 1.2.3") for number in range(1, count + 2)]
            output = notes.render_notes(entries, [], LINK)
            for summary in re.findall(r"<summary>(.*?)</summary>", output):
                self.assertIsNone(VERSION_TRIPLE.search(summary), summary)

    def test_regression_reruns_are_a_fixed_point(self):
        rows = [
            row(1, "feat(core): add x (#1)", type="feat", scope="core"),
            row(2, "fix!: drop y (#2)", type="fix", breaking=True, notes=("y is gone",)),
            row(3, "deps(npm): update x to v2 (#3)", type="deps", scope="npm"),
            row(None, "chore: direct push", type="chore"),
        ]
        sources = {1: {"title": "feat(core): add x", "body": "## Release note\nX is here."},
                   2: {"title": "fix!: drop y", "body": "## Migration\nUse z."},
                   3: {"title": "deps(npm): update x to v2"}}
        heading, rendered, first = released(rows, sources)
        again_heading, again, second = released(rows, sources)
        self.assertEqual((heading, rendered, first), (again_heading, again, second))
        self.assertEqual(notes.write_release_section(first, heading, rendered), first)

    def test_regression_breaking_pr_is_listed_once(self):
        rendered = render([
            row(53, "feat(api)!: drop v1 (#53)", type="feat", scope="api", breaking=True, notes=("v1 is gone",)),
            row(53, "feat(api): add v2 (#53)", type="feat", scope="api"),
        ], {53: {"title": "feat(api)!: drop v1", "body": "## Migration\nMove to v2."}})
        self.assertEqual(rendered.count("[#53]("), 1)
        self.assertNotIn("### ✨ New", rendered)

    def test_regression_old_prs_render_from_titles(self):
        rendered = render([row(546, "fix(allure): fail component mode (#546)", type="fix", scope="allure")], {546: {
            "title": "fix(allure): fail component mode when results are not at the artifact root",
            "body": "## Summary\nWhy.\n## Test plan\n- ran it",
        }})
        self.assertIn("- **allure:** fail component mode when results are not at the artifact root ([#546](", rendered)
        self.assertNotIn("Test plan", rendered)


class BranchFlowOnlyTests(TestCase):
    def test_module_has_no_release_please_path(self):
        for name in REMOVED_NAMES:
            with self.subTest(name):
                self.assertFalse(hasattr(notes, name), name)

    def test_cli_accepts_only_render_release(self):
        for argv, refused in (
            (["--prepare", "--repository", "o/r"], "unrecognized arguments: --prepare"),
            (["--sync-releases", "--repository", "o/r"], "unrecognized arguments: --sync-releases"),
            (["--changelog", "CHANGELOG.md", "--pull-requests", "p.json", "--repository", "o/r"],
             "unrecognized arguments: --pull-requests"),
        ):
            with self.subTest(argv=argv):
                result = subprocess.run(
                    [sys.executable, "scripts/enrich_release_notes.py", *argv],
                    cwd=ROOT, capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(refused, result.stderr)
