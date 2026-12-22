"""Exercise the advisory comparison without requiring an installed toolkit."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

from test_pr_contract import NODE

ROOT = Path(__file__).resolve().parents[1]


class ShadowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if not NODE:
            raise AssertionError("Node.js is required: put node on PATH or set PR_CONTRACT_NODE")

    def test_only_a_fixed_warning_escapes_the_comparison(self):
        for command, code in (
            (None, 127),
            ("""echo 'private' >&2; echo '{"verdict":"pass","findings":[],"skipped":null}'""", 0),
            ("echo '::error::private' >&2; exit 9", 9),
            ("""echo '{"verdict":"fail","findings":[],"skipped":null}'""", 0),
        ):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                if command:
                    cli = Path(directory) / "ci-kit"
                    cli.write_text(f"#!/bin/sh\n{command}\n", encoding="utf-8")
                    cli.chmod(0o700)
                result = subprocess.run(
                    [sys.executable, str(ROOT / "tests/pr_contract_shadow.py")],
                    env={"PATH": directory, "PR_CONTRACT_NODE": NODE}, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.stdout, (
                    f"::warning title=PR contract shadow::fixture-1 warn comparison failed (exit code {code}).\n"
                ))

    def test_preview_keeps_event_text_private(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            for data, code in (
                ("invalid private", 2),
                ("{}", 2),
                (json.dumps({"pull_request": {"title": "private %0A::error::"}}), 1),
            ):
                path.write_text(data, encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, "-m", "ci_kit.cli", "pr-contract", "--event", str(path), "--enforce"],
                    cwd=ROOT / "tools", capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, code)
                self.assertNotIn("private", result.stderr + result.stdout)
                if code == 1:
                    self.assertEqual(json.loads(result.stdout), {
                        "verdict": "fail", "skipped": None,
                        "findings": [{"severity": "error", "title": "PR title"}],
                    })
                else:
                    self.assertEqual(result.stdout, "")
