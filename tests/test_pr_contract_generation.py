"""Guard the generated workflow and the validator's repair instructions."""

import __future__
import ast
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render_pr_contract as generator


class GenerationTests(TestCase):
    def test_self_contained_module(self):
        rendered = generator.render()
        self.assertEqual(rendered, generator.WORKFLOW.read_bytes())
        step = yaml.safe_load(rendered)["jobs"]["contract"]["steps"][0]
        self.assertIn(generator.MODULE.read_text(encoding="utf-8"), step["run"])
        for node in ast.walk(ast.parse(step["run"])):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name, sys.stdlib_module_names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                self.assertIn(node.module, sys.stdlib_module_names)

    def test_annotations_are_deferred_on_older_runners(self):
        script = yaml.safe_load(generator.render())["jobs"]["contract"]["steps"][0]["run"]
        code = compile(script, "pr-contract", "exec", dont_inherit=True)
        self.assertTrue(code.co_flags & __future__.annotations.compiler_flag)
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            event.write_text('{"pull_request":{"title":"feat(core): add x"}}', encoding="utf-8")
            result = subprocess.run(
                [shutil.which("python3.8") or sys.executable, "-I", "-c", script],
                cwd=directory, env={"GITHUB_EVENT_PATH": str(event), "ENFORCE": "false"},
                capture_output=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"::warning title=Release note missing::", result.stdout)

    def test_rejects_actions_expressions_in_the_run_block(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ("MODULE", "TEMPLATE"):
                with self.subTest(source=name):
                    path = Path(directory) / name
                    original = getattr(generator, name).read_bytes()
                    path.write_bytes(original + b"          # ${{ github.event.pull_request.title }}\n")
                    with mock.patch.object(generator, name, path), self.assertRaisesRegex(ValueError, "expression"):
                        generator.render()

    def test_validator_detects_drift_and_generator_repairs_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            (root / "copier.yml").write_text("broken: [", encoding="utf-8")
            workflow = root / generator.WORKFLOW.relative_to(ROOT)
            original = workflow.read_bytes()
            workflow.write_bytes(original.replace(b"sys.exit(main())", b"sys.exit(0)"))
            result = subprocess.run(
                [sys.executable, "scripts/validate.py", "--static", "--skip-suites"],
                cwd=root, capture_output=True, timeout=60,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"python scripts/render_pr_contract.py", result.stderr)
            self.assertIn(b"copier.yml: YAML parse failed:", result.stderr)
            for _ in range(2):
                subprocess.run([sys.executable, "scripts/render_pr_contract.py"], cwd=root, check=True, timeout=10)
                self.assertEqual(workflow.read_bytes(), original)
