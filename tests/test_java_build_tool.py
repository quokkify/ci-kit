import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parent))

from java_build_tool_shadow import CASES, ROOT, fixture


class JavaBuildToolTests(TestCase):
    def test_preview(self):
        for markers, tool in zip(CASES, (
            "maven", "gradle", "gradle", "gradle", None, None, None, "gradle", "gradle", "maven",
        ), strict=True):
            with self.subTest(markers=markers), tempfile.TemporaryDirectory() as directory:
                fixture(Path(directory), markers)
                result = subprocess.run(
                    [sys.executable, "-m", "ci_kit.cli", "java-build-tool", "--repo", directory, "--format", "json"],
                    cwd=ROOT / "tools", capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0 if tool else 2)
                self.assertEqual(result.stdout, f'{{"tool":"{tool}"}}\n' if tool else "")
                self.assertEqual(result.stderr, "" if tool else "Could not detect Gradle or Maven\n")

    def test_wrong_tool_or_status_only_warns_once(self):
        for tool, code in (("gradle", 0), ("maven", 2)):
            with self.subTest(tool=tool), tempfile.TemporaryDirectory() as directory:
                cli = Path(directory) / "ci-kit"
                cli.write_text(f"""#!/bin/sh
echo '{{"tool":"{tool}"}}'
exit {code}
""")
                cli.chmod(0o755)
                result = subprocess.run(
                    [sys.executable, str(ROOT / "tests/java_build_tool_shadow.py")],
                    env={"PATH": directory + os.pathsep + os.environ["PATH"]},
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.stdout, "::warning title=Java build tool shadow::Comparison failed.\n")
