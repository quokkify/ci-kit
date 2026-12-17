"""Guard the generated workflow and the validator's repair instructions."""

import ast
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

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

    def test_validator_detects_drift_and_generator_repairs_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / "scripts", root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            for path in (generator.WORKFLOW, generator.MODULE):
                target = root / path.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            workflow = root / generator.WORKFLOW.relative_to(ROOT)
            original = workflow.read_bytes()
            workflow.write_bytes(original.replace(b"sys.exit(main())", b"sys.exit(0)"))
            result = subprocess.run(
                [sys.executable, "scripts/validate.py", "--static", "--skip-suites"],
                cwd=root, capture_output=True, timeout=10,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"python scripts/render_pr_contract.py", result.stderr)
            for _ in range(2):
                subprocess.run([sys.executable, "scripts/render_pr_contract.py"], cwd=root, check=True, timeout=10)
                self.assertEqual(workflow.read_bytes(), original)
