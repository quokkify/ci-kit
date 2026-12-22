import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from unittest import TestCase

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/pr-contract.yml"
CALLER = ROOT / "modules/core/template/.github/workflows/pr-contract.yml.jinja"
# Absolute, because the step runs without PATH. The shadow test replaces PATH and passes it down.
NODE = os.environ.get("PR_CONTRACT_NODE") or shutil.which("node")
spec = importlib.util.spec_from_file_location("enrich_release_notes", ROOT / "scripts/enrich_release_notes.py")
assert spec and spec.loader
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)
helpers_spec = importlib.util.spec_from_file_location("validate_helpers", ROOT / "scripts/validate_helpers.py")
assert helpers_spec and helpers_spec.loader
helpers = importlib.util.module_from_spec(helpers_spec)
helpers_spec.loader.exec_module(helpers)

NOTE = "## Release note\n\nYou can now upload one results directory per component.\n"
MIGRATION = "## Migration\n\n1. Rename `x` to `y`.\n"


def event(title: str, body: str = "", *, labels: tuple[str, ...] = (), login: str = "octocat",
          user_type: str = "User", branch: str = "feat/x") -> dict[str, Any]:
    return {"pull_request": {
        "title": title,
        "body": body,
        "labels": [{"name": name} for name in labels],
        "user": {"login": login, "type": user_type},
        "head": {"ref": branch},
    }}


def unreachable_lines(script: str) -> list[int]:
    """Line numbers of statements after return, throw, break or continue in esbuild's output."""
    found, after = [], None
    for number, line in enumerate(script.splitlines(), 1):
        text = line.lstrip()
        if not text or text.startswith("//"):
            continue
        indent = len(line) - len(text)
        if after is not None:
            # Deeper lines and closing brackets at the same depth still belong to the statement.
            if indent > after or (indent == after and text[0] in ")]}"):
                continue
            if indent == after and not text.startswith(("case ", "default:")):
                found.append(number)
            after = None
        if re.match(r"(return|throw|break|continue)\b", text):
            after = indent
    return found


class PrContractTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        cls.workflow = workflow
        cls.step = workflow["jobs"]["contract"]["steps"][0]

    def run_check(self, payload: dict[str, Any], *, enforce: bool = False) -> tuple[int, str, str]:
        code, stdout, stderr, summary = self.run_check_streams(payload, enforce=enforce)
        return code, stdout + stderr, summary

    def run_check_streams(self, payload: dict[str, Any], *, enforce: bool) -> tuple[int, str, str, str]:
        self.assertEqual(self.step["shell"], "node {0}")
        with tempfile.TemporaryDirectory(prefix="pr-contract-") as temporary:
            event_path = Path(temporary) / "event.json"
            summary_path = Path(temporary) / "summary.md"
            event_path.write_text(json.dumps(payload), encoding="utf-8")
            # As the runner does it: a file without an extension.
            script_path = Path(temporary) / "step"
            script_path.write_text(self.step["run"], encoding="utf-8")
            result = subprocess.run(
                [NODE, str(script_path)],
                env={
                    "GITHUB_EVENT_PATH": str(event_path),
                    "GITHUB_STEP_SUMMARY": str(summary_path),
                    "ENFORCE": "true" if enforce else "false",
                },
                cwd=temporary, capture_output=True, check=False, timeout=5,
            )
            summary = summary_path.read_text(encoding="utf-8") if summary_path.exists() else ""
        # Decode without universal newline translation so raw CRs remain detectable.
        return result.returncode, result.stdout.decode(), result.stderr.decode(), summary

    def test_harness_keeps_stderr_and_raw_carriage_returns(self):
        self.step = {**self.step, "run": "console.log('ok'); process.stderr.write('::error::x\\ry')"}
        code, output, _ = self.run_check(event("chore(core): check streams"))
        self.assertEqual(code, 0)
        self.assertEqual(output, "ok\n::error::x\ry")

    def assert_contract(self, payload: dict[str, Any], *, errors: tuple[str, ...] = (), warnings: tuple[str, ...] = (),
                        notices: tuple[str, ...] = ()) -> str:
        code, output, _ = self.run_check(payload, enforce=True)
        self.assertEqual(code, 1 if errors else 0, output)
        for kind, titles in (("error", errors), ("warning", warnings), ("notice", notices)):
            reported = {line.split("::", 2)[1].split("title=", 1)[1] for line in output.splitlines()
                        if line.startswith(f"::{kind} ")}
            self.assertEqual(reported, set(titles), output)
        return output

    @staticmethod
    def contract_cases():
        return {
            "feat with release note": (event("feat(allure): upload one directory per component", NOTE), {}),
            "feat without release note": (
                event("feat(allure): upload one directory per component", "## Summary\nlong"),
                {"errors": ("Release note missing",)},
            ),
            "legacy highlight counts": (event("feat(core): add x", "## Highlight\nUsers get x."), {}),
            "comment-only release note": (
                event("perf(core): faster x", "## Release note\n<!-- guidance -->\n"),
                {"errors": ("Release note missing",)},
            ),
            "fenced heading is not a section": (
                event("feat(core): add x", "## Usage example\n```md\n## Release note\ntext\n```\n"),
                {"errors": ("Release note missing",)},
            ),
            "fix without note is a notice": (event("fix(core): stop the crash on start"), {"notices": ("Release note suggested",)}),
            "chore needs nothing": (event("chore(ci-kit): update the shared template"), {}),
            "title-only label": (event("feat(core): add x", labels=("release-notes: title-only",)), {}),
            "internal label": (event("feat(core): add x", labels=("release-notes: internal",)), {}),
            "breaking needs both": (
                event("feat(api)!: drop v1 endpoints"),
                {"errors": ("Release note missing", "Migration missing")},
            ),
            "breaking with alias heading": (event("fix(api)!: drop v1 endpoints", NOTE + "## Breaking change\n\nUse v2.\n"), {}),
            "breaking label does not waive migration": (
                event("feat(api)!: drop v1", NOTE, labels=("release-notes: title-only",)),
                {"errors": ("Migration missing",)},
            ),
            "workflow characters": (event("bad %0A::warning::x\r\n::error::y"), {"errors": ("PR title",)}),
            "mixed levels": (event("fix(core): change file.py"), {
                "warnings": ("Technical title",), "notices": ("Release note suggested",),
            }),
            "missing scope": (event("feat: add x", NOTE), {"errors": ("PR title",)}),
            "unknown type": (event("feature(core): add x", NOTE), {"errors": ("PR title",)}),
            "long technical title": (
                event("fix(core): handle the edge case in safe_extract.py when the parse_args() call gets odd input", NOTE),
                {"warnings": ("Long title", "Technical title")},
            ),
            "long note": (
                event("feat(core): add x", "## Release note\n\n" + "word " * 70 + "\n\n- list\n"),
                {"warnings": ("Long release note",)},
            ),
            "heading in migration": (
                event("feat(api)!: drop v1", NOTE + "## Migration\n\n### Steps\n1. Do it.\n"),
                {"warnings": ("Unsafe markup",)},
            ),
            "setext line in usage example prose": (
                event("feat(core): add x", NOTE + "## Usage example\n\nTitle\n---\n```yaml\na: 1\n```\n"),
                {"warnings": ("Unsafe markup",)},
            ),
            "fenced heading is fine": (
                event("feat(core): add x", NOTE + "## Usage example\n\n```md\n# Title\n---\n<!-- x\n```\n"),
                {},
            ),
            "unterminated comment": (
                event("feat(core): add x", NOTE + "## Migration\n\n<!-- guidance that lost its end\n"),
                {"warnings": ("Unsafe markup",)},
            ),
            "unsafe markup": (
                event("feat(core): add x", "## Release note\nSee <details><summary>x 1.2.3</summary>.\n"),
                {"warnings": ("Unsafe markup",)},
            ),
        }

    def test_contract_cases(self):
        for name, (payload, expected) in self.contract_cases().items():
            with self.subTest(name):
                self.assert_contract(payload, **expected)

    @staticmethod
    def bot_cases():
        return (
            event("update dependency x", login="renovate[bot]", user_type="Bot"),
            event("chore(main): release 1.2.0", login="github-actions[bot]", user_type="Bot",
                  branch="release-please--branches--main"),
            event("chore: bump", login="dependabot[bot]"),
        )

    def test_bot_authors_are_exempt(self):
        for payload in self.bot_cases():
            with self.subTest(login=payload["pull_request"]["user"]["login"]):
                output = self.assert_contract(payload, notices=("PR contract",))
                self.assertIn("Skipped", output)

    def test_regression_bot_like_branch_names_do_not_exempt_a_human_or_fork(self):
        for branch in ("renovate/x", "release-please--branches--main", "ci-kit/update", "automation/y"):
            with self.subTest(branch=branch):
                self.assert_contract(event("feat: add x", branch=branch), errors=("PR title",))

    def test_warn_mode_reports_errors_as_warnings_and_passes(self):
        code, output, summary = self.run_check(event("feat(api)!: drop v1"))
        self.assertEqual(code, 0, output)
        self.assertIn("::warning title=Release note missing::", output)
        self.assertIn("::warning title=Migration missing::", output)
        self.assertNotIn("::error", output)
        self.assertIn("Warn mode", summary)

    def test_failure_message_is_the_fill_in_instruction(self):
        _, output, summary = self.run_check(event("feat(core): add x"), enforce=True)
        line = next(line for line in output.splitlines() if line.startswith("::error title=Release note missing::"))
        self.assertIn("%0A%0A## Release note%0A%0A<one paragraph", line)
        self.assertNotIn("\r", output)
        self.assertIn("## Release note\n\n<one paragraph, at most 300 characters", summary)
        self.assertIn('label "release-notes: title-only"', summary)

    def test_regression_check_script_has_no_unreachable_code(self):
        self.assertEqual(unreachable_lines(self.step["run"]), [])
        planted = "function f(a) {\n  if (a) {\n    return [\n      a\n    ];\n    a();\n  }\n}\n"
        self.assertEqual(unreachable_lines(planted), [6])

    def test_check_script_needs_only_the_file_module_of_node(self):
        script = self.step["run"]
        self.assertEqual(set(re.findall(r"\brequire\(([^)]*)\)", script)), {'"node:fs"'})
        self.assertNotRegex(script, r"\bimport\s*\(|\bfetch\s*\(|\bgetBuiltinModule\b")

    def test_workflow_reads_only_the_event_payload(self):
        job = self.workflow["jobs"]["contract"]
        self.assertEqual(self.workflow["permissions"], {})
        self.assertEqual(job["permissions"], {})
        self.assertEqual(len(job["steps"]), 1)
        self.assertNotIn("uses", job["steps"][0])
        self.assertNotIn("${{", job["steps"][0]["run"])
        trigger = self.workflow.get("on", self.workflow.get(True))
        self.assertEqual(trigger["workflow_call"]["inputs"]["enforce"], {
            "description": "Fail the check on contract errors; false reports them as warnings.",
            "type": "boolean", "default": False,
        })

    def test_core_caller_runs_on_edits_and_label_changes_in_warn_mode(self):
        caller = yaml.safe_load(CALLER.read_text(encoding="utf-8").replace("{% raw %}", "").replace("{% endraw %}", "")
                                .replace("{{ toolkit_version }}", "v9.9.9"))
        trigger = caller.get("on", caller.get(True))
        self.assertEqual(
            set(trigger["pull_request"]["types"]),
            {"opened", "edited", "synchronize", "reopened", "ready_for_review", "labeled", "unlabeled"},
        )
        self.assertNotIn("pull_request_target", trigger)
        self.assertEqual(caller["permissions"], {})
        self.assertEqual(caller["jobs"]["contract"]["uses"], "quokkify/ci-kit/.github/workflows/pr-contract.yml@v9.9.9")
        self.assertEqual(caller["jobs"]["contract"]["with"], {"enforce": False})


class GeneratedWorkflowTests(TestCase):
    """The required check needs no Node.js to find a stale or hand-edited workflow."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="pr-contract-guard-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        script = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["contract"]["steps"][0]["run"]
        self.sources = re.findall(r"(?m)^// source: (.+)$", script)
        for name in (".github/workflows/pr-contract.yml", *self.sources):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)

    def change(self, name: str, old: str, new: str) -> None:
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def assert_stale(self) -> None:
        errors = helpers.pr_contract_errors(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("node scripts/render-pr-contract.mjs", errors[0])

    def test_committed_workflow_is_current(self):
        self.assertEqual(helpers.pr_contract_errors(ROOT), [])
        self.assertEqual(helpers.pr_contract_errors(self.root), [])

    def test_sources_cover_the_rules_the_template_and_the_renderer(self):
        self.assertLessEqual({
            "plugins/builtin/decisions/src/pr-contract-workflow.ts", "plugins/builtin/decisions/src/pr-contract.ts",
            "plugins/builtin/decisions/src/python-text.ts", "scripts/pr_contract.yml.in",
            "scripts/render-pr-contract.mjs",
        }, set(self.sources))

    def test_one_changed_character_in_any_source_is_found(self):
        for name in self.sources:
            with self.subTest(name):
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                self.assert_stale()
                path.write_bytes(original)

    def test_one_changed_character_in_the_template_is_found(self):
        self.change("scripts/pr_contract.yml.in", "timeout-minutes: 5", "timeout-minutes: 6")
        self.assert_stale()

    def test_hand_edits_of_the_workflow_are_found(self):
        workflow = ".github/workflows/pr-contract.yml"
        original = (self.root / workflow).read_text(encoding="utf-8")
        for name, old, new in (
            ("script", "PR contract: cannot", "PR contract: Cannot"),
            ("job", "permissions: {}", "permissions: {contents: write}"),
            ("lost indentation", "\n          function ", "\nfunction "),
            ("line after the script", original[-20:], original[-20:] + "      - run: id\n"),
            ("source list", "          // source: scripts/render-pr-contract.mjs\n", ""),
        ):
            with self.subTest(name):
                (self.root / workflow).write_text(original, encoding="utf-8")
                self.change(workflow, old, new)
                self.assert_stale()

    def test_missing_files_are_reported(self):
        (self.root / "scripts/pr_contract.yml.in").unlink()
        self.assert_stale()
