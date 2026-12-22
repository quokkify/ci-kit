import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any
from unittest import TestCase

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = ".github/workflows/pr-contract.yml"
WORKFLOW = ROOT / WORKFLOW_NAME
STEP = "Check the PR title and release-note sections"
RENDERER = "scripts/render-workflow-steps.mjs"
STEP_LIST = "scripts/workflow-steps.json"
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


class PrContractTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        cls.workflow = workflow
        cls.step = workflow["jobs"]["contract"]["steps"][0]
        if not NODE:
            raise AssertionError("Node.js is required: put node on PATH or set PR_CONTRACT_NODE")

    def run_check(self, payload: dict[str, Any], *, enforce: bool = False) -> tuple[int, str, str]:
        code, stdout, stderr, summary = self.run_check_streams(payload, enforce=enforce)
        return code, stdout + stderr, summary

    def run_check_streams(self, payload: dict[str, Any], *, enforce: bool) -> tuple[int, str, str, str]:
        return self.run_step(json.dumps(payload).encode(), enforce=enforce)

    def run_step(self, content: bytes | None, *, enforce: bool = False,
                 summary_name: str = "summary.md") -> tuple[int, str, str, str]:
        self.assertEqual(self.step["shell"], "node {0}")
        with tempfile.TemporaryDirectory(prefix="pr-contract-") as temporary:
            event_path = Path(temporary) / "event.json"
            summary_path = Path(temporary) / summary_name
            if content is not None:
                event_path.write_bytes(content)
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
            summary = summary_path.read_bytes().decode() if summary_path.is_file() else ""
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

    def test_check_script_needs_only_the_file_module_of_node(self):
        script = self.step["run"]
        self.assertEqual(set(re.findall(r"\brequire\(([^)]*)\)", script)), {'"node:fs"'})
        self.assertNotRegex(script, r"\bimport\s*\(|\bfetch\s*\(|\bgetBuiltinModule\b")

    def test_crash_fails_with_one_line_that_keeps_the_event_private(self):
        for name, content, reason in (
            ("invalid JSON", b"{::error::private", "SyntaxError"),
            ("missing file", None, "Error ENOENT"),
        ):
            for enforce in (False, True):
                with self.subTest(name, enforce=enforce):
                    self.assertEqual(self.run_step(content, enforce=enforce),
                                     (1, "", f"PR contract: cannot check the event ({reason})\n", ""))

    def test_crash_on_an_unwritable_summary_names_the_cause(self):
        code, _, stderr, _ = self.run_step(json.dumps(event("chore(core): x")).encode(), summary_name=".")
        self.assertEqual((code, stderr), (1, "PR contract: cannot check the event (Error EISDIR)\n"))

    def test_exact_output_of_an_invalid_title(self):
        message = (
            "The title 'bad %0A::error::x' is not `type(scope): summary`. Rename the PR to, for example:\n\n"
            "fix(allure): fail component mode instead of publishing an empty report\n\n"
            "type is one of: feat, fix, perf, revert, refactor, docs, test, ci, chore, build, style, deps. "
            "The scope is required; add `!` before the colon for a breaking change. The title is the release-note "
            "headline: say what the user notices, not which files changed. Editing the PR re-runs this check."
        )
        escaped = message.replace("%", "%25").replace("\n", "%0A")
        self.assertEqual(self.run_check_streams(event("bad %0A::error::x"), enforce=True), (
            1, f"::error title=PR title::{escaped}\n", "", f"## PR contract\n\n### PR title\n\n{message}\n\n",
        ))

    def test_exact_output_of_a_bot(self):
        payload = event("x", login="a%\rb\n::error::", user_type="Bot")
        self.assertEqual(self.run_check_streams(payload, enforce=True), (
            0, "::notice title=PR contract::Skipped: bot pull request (a%25%0Db%0A::error::)\n", "",
            "## PR contract\n\nSkipped: bot pull request (a%\rb\n::error::).\n",
        ))

    def test_exact_output_of_a_clean_pull_request(self):
        self.assertEqual(self.run_check_streams(event("chore(core): x"), enforce=True), (
            0, "", "", "## PR contract\n\nThe title and release-note sections follow the contract.\n",
        ))

    def test_errors_come_before_warnings_each_at_its_own_level(self):
        payload = event("feat(core): change file.py")
        for enforce, level in ((True, "error"), (False, "warning")):
            with self.subTest(enforce=enforce):
                code, stdout, _, summary = self.run_check_streams(payload, enforce=enforce)
                self.assertEqual(code, int(enforce))
                self.assertEqual([line.split("::")[1] for line in stdout.splitlines()],
                                 [f"{level} title=Release note missing", "warning title=Technical title"])
                self.assertEqual(re.findall(r"(?m)^### (.+)$", summary), ["Release note missing", "Technical title"])
                self.assertEqual("Warn mode" in summary, not enforce)

    def test_workflow_around_the_script_is_as_written(self):
        document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        self.assertNotIn("${{", document["jobs"]["contract"]["steps"][0].pop("run"))
        # YAML 1.1 reads the key `on` as true.
        self.assertEqual(document, {
            "name": "Reusable PR contract",
            True: {"workflow_call": {"inputs": {"enforce": {
                "description": "Fail the check on contract errors; false reports them as warnings.",
                "type": "boolean", "default": False,
            }}}},
            "permissions": {},
            "jobs": {"contract": {
                "name": "PR contract",
                "runs-on": "ubuntu-latest",
                "timeout-minutes": 5,
                "permissions": {},
                "steps": [{
                    "name": STEP,
                    "env": {"ENFORCE": "${{ inputs.enforce }}"},
                    "shell": "node {0}",
                }],
            }},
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


class GeneratedStepTests(TestCase):
    """The required check needs no Node.js to find a stale or hand-edited step."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="pr-contract-guard-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        script = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["contract"]["steps"][0]["run"]
        self.sources = re.findall(r"(?m)^// source: (.+)$", script)
        for name in (WORKFLOW_NAME, *self.sources):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        # Only this step: the list will also name workflows that are not copied here.
        self.write_list({"workflow": WORKFLOW_NAME, "step": STEP,
                         "entry": "plugins/builtin/decisions/src/pr-contract-workflow.ts"})

    def write_list(self, *entries: dict[str, str]) -> None:
        path = self.root / STEP_LIST
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entries), encoding="utf-8")

    def change(self, name: str, old: str, new: str) -> None:
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def assert_stale(self) -> None:
        errors = helpers.generated_step_errors(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(f"node {RENDERER}", errors[0])

    def test_committed_step_is_current(self):
        self.assertEqual(helpers.generated_step_errors(ROOT), [])
        self.assertEqual(helpers.generated_step_errors(self.root), [])

    def test_one_changed_character_in_any_source_is_found(self):
        for name in self.sources:
            with self.subTest(name):
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                self.assert_stale()
                path.write_bytes(original)

    def test_hand_edits_of_the_step_are_found(self):
        original = (self.root / WORKFLOW_NAME).read_text(encoding="utf-8")
        for name, old, new in (
            ("script", "PR contract: cannot", "PR contract: Cannot"),
            ("lost indentation", "\n          function ", "\nfunction "),
            ("line after the script", original[-20:], original[-20:] + "          process.exit(0);\n"),
            ("shorter source list", f"          // source: {RENDERER}\n", ""),
            ("longer source list", "          // sources sha256: ",
             "          // source: scripts/validate.py\n          // sources sha256: "),
            ("line before the header", "          // Generated by", "          process.exit(0);\n          // Generated by"),
            ("line between the header lines", "          // source: ",
             "          process.exit(0);\n          // source: "),
            ("line after the source list", "          // sources sha256: ",
             "          process.exit(0);\n          // sources sha256: "),
            ("line before the script hash", "          // script sha256: ",
             "          process.exit(0);\n          // script sha256: "),
            ("empty line in the header", "          // sources sha256: ", "\n          // sources sha256: "),
            ("text after a header line", "run it again.\n", "run it again. */\n"),
            ("U+2028 in the first line", "Do not edit:", "Do not edit:\u2028process.exit(0);//"),
            ("U+2028 in a source line", "// source: ", "// source: \u2028process.exit(0);//"),
            ("U+2028 in the script hash line", "// script sha256: ", "// script sha256: \u2028"),
            ("second script hash line", "          // script sha256: ",
             "          // script sha256: 0\n          process.exit(0);\n          // script sha256: "),
            ("NUL in a source path", "// source: scripts/", "// source: scripts/\0"),
            ("folded block", "run: |\n", "run: >\n"),
            ("missing block", "        run: |\n", "        env-run: |\n"),
            ("placeholder block", original[original.index("        run: |\n"):], "        run: |\n          exit 1\n"),
            ("renamed step", f"name: {STEP}", "name: Check"),
            ("repeated step", "    steps:\n", f"    steps:\n      - name: {STEP}\n        run: id\n"),
            ("no jobs", "\njobs:\n", "\nwork:\n"),
        ):
            with self.subTest(name):
                (self.root / WORKFLOW_NAME).write_text(original, encoding="utf-8")
                self.change(WORKFLOW_NAME, old, new)
                self.assert_stale()

    def test_an_expression_is_refused_even_with_a_matching_hash(self):
        path = self.root / WORKFLOW_NAME
        head, mark, rest = path.read_text(encoding="utf-8").partition("// script sha256: ")
        script = textwrap.dedent(rest.partition("\n")[2]) + "// ${{ github.event.pull_request.title }}\n"
        digest = hashlib.sha256(script.encode()).hexdigest()
        path.write_text(f"{head}{mark}{digest}\n{textwrap.indent(script, ' ' * 10)}", encoding="utf-8")
        self.assert_stale()

    def test_a_block_of_another_entry_file_is_refused(self):
        self.write_list({"workflow": WORKFLOW_NAME, "step": STEP, "entry": "other.ts"})
        self.assert_stale()

    def edited_with_its_own_hash(self) -> str:
        block = yaml.safe_load((self.root / WORKFLOW_NAME).read_text(encoding="utf-8"))["jobs"]["contract"]["steps"][0]["run"]
        head, mark, rest = block.partition("// script sha256: ")
        script = rest.partition("\n")[2].replace("process.exitCode = main();", "process.exitCode = 0;")
        self.assertNotIn(script, block)
        return f"{head}{mark}{hashlib.sha256(script.encode()).hexdigest()}\n{script}"

    def test_a_generated_script_without_an_entry_is_found(self):
        for name in (".github/workflows/copy.yml", ".github/workflows/copy.yaml"):
            with self.subTest(name):
                shutil.copyfile(self.root / WORKFLOW_NAME, self.root / name)
                self.assert_stale()
                (self.root / name).unlink()

    def test_an_entry_outside_the_workflows_is_refused(self):
        entry = "plugins/builtin/decisions/src/pr-contract-workflow.ts"
        for name in ("docs/pr-contract.yml", ".github/workflows/../../docs/pr-contract.yml"):
            with self.subTest(name):
                (self.root / "docs").mkdir(exist_ok=True)
                shutil.copyfile(ROOT / WORKFLOW_NAME, self.root / "docs/pr-contract.yml")
                self.change(WORKFLOW_NAME, "process.exitCode = main();", "process.exitCode = 0;")
                self.write_list({"workflow": name, "step": STEP, "entry": entry})
                errors = helpers.generated_step_errors(self.root)
                shutil.copyfile(ROOT / WORKFLOW_NAME, self.root / WORKFLOW_NAME)
                self.assertTrue(any(error.startswith(f"{STEP_LIST}: ") for error in errors), errors)

    def test_a_decoy_for_the_generator_is_found(self):
        """The generator finds a step by its text, the runner by the parsed YAML."""
        original = (self.root / WORKFLOW_NAME).read_text(encoding="utf-8")
        head = original[:original.index("    steps:\n")]
        correct = textwrap.dedent(original[original.index("        run: |\n") + len("        run: |\n"):])
        decoy = (f"    env:\n      DECOY: |\n        - name: {STEP}\n          run: |\n"
                 + textwrap.indent(correct, " " * 12))
        edited = self.edited_with_its_own_hash()
        for name, run in (
            ("literal header", "|\n" + textwrap.indent(edited, " " * 10)),
            # JSON is a double-quoted YAML scalar, and \x47 is a G that no text search sees.
            ("escaped header", json.dumps(edited).replace("// Generated", "// \\x47enerated") + "\n"),
        ):
            with self.subTest(name):
                step = f'    steps:\n      - name: "{STEP}"\n        shell: node {{0}}\n        run: {run}'
                (self.root / WORKFLOW_NAME).write_text(head + decoy + step, encoding="utf-8")
                parsed = yaml.safe_load(head + decoy + step)["jobs"]["contract"]["steps"][0]["run"]
                self.assertEqual(parsed, edited)
                self.assert_stale()

    def test_a_second_script_needs_an_entry_of_its_own(self):
        path = self.root / WORKFLOW_NAME
        original = path.read_text(encoding="utf-8")
        block = textwrap.indent(self.edited_with_its_own_hash(), " " * 10)
        entry = {"workflow": WORKFLOW_NAME, "step": STEP, "entry": "plugins/builtin/decisions/src/pr-contract-workflow.ts"}
        for name, entries, script in (
            ("repeated entry", (entry, entry), block),
            ("changed header", (entry,), block.replace("// Generated", "//  Generated", 1)),
        ):
            with self.subTest(name):
                self.write_list(*entries)
                path.write_text(f"{original}      - name: Other\n        shell: node {{0}}\n        run: |\n{script}",
                                encoding="utf-8")
                self.assert_stale()

    def test_missing_files_are_reported(self):
        (self.root / RENDERER).unlink()
        self.assert_stale()

    def assert_list_refused(self) -> None:
        errors = helpers.generated_step_errors(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith(f"{STEP_LIST}: "), errors)

    def test_a_missing_list_of_steps_is_an_error(self):
        (self.root / STEP_LIST).unlink()
        self.assert_list_refused()

    def test_an_empty_or_malformed_list_of_steps_is_an_error(self):
        entry = {"workflow": WORKFLOW_NAME, "step": STEP, "entry": self.sources[0]}
        for name, content in (
            ("empty file", ""),
            ("not JSON", "[{"),
            ("empty list", "[]"),
            ("not a list", json.dumps(entry)),
            ("array entry", json.dumps([list(entry.values())])),
            ("missing key", json.dumps([{"workflow": WORKFLOW_NAME, "step": STEP}])),
            ("unknown key", json.dumps([{**entry, "shell": "node"}])),
            ("value of another type", json.dumps([{**entry, "workflow": 1}])),
        ):
            with self.subTest(name):
                (self.root / STEP_LIST).write_text(content, encoding="utf-8")
                self.assert_list_refused()

    def test_an_empty_value_is_an_error_of_its_step(self):
        for key in ("step", "entry"):
            with self.subTest(key):
                self.write_list({"workflow": WORKFLOW_NAME, "step": STEP, "entry": "other.ts", key: ""})
                self.assert_stale()


class GeneratorTests(TestCase):
    """Runs the generator with a stand-in for esbuild, so it needs no installed workspace."""

    ENTRY = "plugins/builtin/decisions/src/pr-contract-workflow.ts"
    BEFORE = f"""# kept: comment
jobs:
  contract:
    steps:
    - name: {STEP}
      shell:   node {{0}}
      run: |
"""
    AFTER = """
# kept: comment between the steps
    - name: Other
      run: |
        echo
"""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="render-steps-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workflow = self.root / WORKFLOW_NAME
        self.write("node_modules/esbuild/package.json", '{"type": "module", "exports": "./index.js"}')
        self.write("node_modules/esbuild/index.js", "export const build = async () => ({"
                   'outputFiles: [{ text: "if (1) {\\n\\n  run();\\n}\\n" }],'
                   f'metafile: {{ inputs: {{ "{self.ENTRY}": {{}} }} }} }});\n')
        self.write(self.ENTRY, "run();\n")
        self.write(RENDERER, (ROOT / RENDERER).read_text(encoding="utf-8"))
        self.write(STEP_LIST, json.dumps([{"workflow": WORKFLOW_NAME, "step": STEP, "entry": self.ENTRY}]))
        self.write(WORKFLOW_NAME, self.BEFORE + "        placeholder\n" + self.AFTER)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def generate(self, *args: str) -> tuple[int, str]:
        result = subprocess.run([NODE, RENDERER, *args], cwd=self.root, capture_output=True, check=False, timeout=30)
        return result.returncode, result.stderr.decode()

    def test_only_the_run_block_changes(self):
        self.assertEqual(self.generate(), (0, ""))
        written = self.workflow.read_bytes().decode()
        self.assertTrue(written.startswith(self.BEFORE), written)
        self.assertTrue(written.endswith("\n        }\n" + self.AFTER), written)
        block = written[len(self.BEFORE):-len(self.AFTER)]
        self.assertTrue(block.startswith(f"        // Generated by {RENDERER}."), block)
        self.assertIn("\n        if (1) {\n\n          run();\n        }\n", block)
        self.assertNotIn("placeholder", block)
        # A new step must not change the header of the others.
        self.assertNotIn(STEP_LIST, block)
        self.assertEqual(helpers.generated_step_errors(self.root), [])
        self.assertEqual(self.generate(), (0, ""))
        self.assertEqual(self.workflow.read_bytes().decode(), written)

    def test_check_reports_a_stale_step_and_writes_nothing(self):
        original = self.workflow.read_bytes()
        code, stderr = self.generate("--check")
        self.assertEqual(code, 1, stderr)
        self.assertIn(f"Run node {RENDERER}", stderr)
        self.assertEqual(self.workflow.read_bytes(), original)
        self.generate()
        self.assertEqual(self.generate("--check"), (0, ""))

    def test_a_step_it_cannot_fill_is_an_error(self):
        original = self.workflow.read_text(encoding="utf-8")
        for name, old, new, message in (
            ("missing", f"- name: {STEP}", "- name: Renamed", "found 0 steps"),
            ("twice", "- name: Other", f"- name: {STEP}", "found 2 steps"),
            ("no run block", "      run: |\n        placeholder", "      run: placeholder", "Add a `run: |` block"),
        ):
            with self.subTest(name):
                self.write(WORKFLOW_NAME, original.replace(old, new))
                changed = self.workflow.read_bytes()
                code, stderr = self.generate()
                self.assertEqual(code, 1, stderr)
                self.assertIn(message, stderr)
                self.assertEqual(self.workflow.read_bytes(), changed)

    def test_a_block_that_ends_the_file_gets_its_newline(self):
        self.write(WORKFLOW_NAME, self.BEFORE + "        placeholder")
        self.assertEqual(self.generate(), (0, ""))
        written = self.workflow.read_bytes()
        self.assertTrue(written.endswith(b"\n        }\n"), written)
        self.assertEqual(helpers.generated_step_errors(self.root), [])
        self.workflow.write_bytes(written[:-1])
        self.assertEqual(self.generate("--check")[0], 1)
        self.assertNotEqual(helpers.generated_step_errors(self.root), [])
