"""Controls of the advisory Node package manager shadow, tests/node_package_manager_shadow.py."""

import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import node_package_manager_shadow as shadow
from node_package_manager_shadow import CASES


class ShadowControlTests(TestCase):
    def test_download_classification_rejects_unrelated_errors(self):
        case = next(case for case in CASES if case.name == "missing release")
        row = dict(code=1, error="Error: Invalid package manager specification")
        result = subprocess.CompletedProcess([], 0, "{}", "")
        self.assertFalse(shadow.download_matches(case, row, result, {"registry": "http://localhost"}))

    def test_sabotaged_candidate_prints_exactly_one_warning(self):
        row = dict(code=0, outputs=dict(name="npm", classic="false"), commands=["npm install"])
        batch = dict(rows=[row, row], catalog={"releases": {"pnpm/9.1.2": {"sha512": "aa"}}})
        output = dict(name="npm", classic=False, version=None, strategy="npm install --extra")
        bad = subprocess.CompletedProcess([], 0, json.dumps(output), "")
        with patch.object(shadow, "reference", return_value=batch), patch.object(shadow, "candidate", return_value=bad):
            with redirect_stdout(io.StringIO()) as stream:
                shadow.main([CASES[6]])
        self.assertEqual(stream.getvalue(), shadow.WARNING.format(case="npm empty directory (workflow)") + "\n")
