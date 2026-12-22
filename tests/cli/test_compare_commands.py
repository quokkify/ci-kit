import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_commands
from compare_commands import COMMANDS, KNOWN, REFERENCE, compare

HELP = 'import sys\nif "--help" in sys.argv:\n    print(f"usage: stub {sys.argv[1]} [-h]")\n    raise SystemExit\n'
FORWARD = (HELP + "import subprocess\n"
           'result = subprocess.run([sys.executable, "-m", "ci_kit.cli", *sys.argv[1:]], capture_output=True)\n'
           "sys.stdout.buffer.write(result.stdout)\n")
CASE = """from compare_commands import Case

CASES = [Case("maven", ("--repo", "{{repo}}"), lambda repo: (repo / "pom.xml").touch(), {difference!r})]
SHADOWS = []
"""


class CompareCommandsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def stub(self, source):
        path = self.directory / "stub.py"
        path.write_text(source, encoding="utf-8")
        return [sys.executable, str(path)]

    def run_compare(self, candidate, **options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            failures = compare(candidate, **options)
        return failures, output.getvalue()

    def fixtures(self, difference="", module="java_build_tool", headings=("Stated",)):
        commands = self.directory / "commands"
        known = self.directory / "known"
        commands.mkdir()
        known.mkdir()
        (commands / f"{module}.py").write_text(CASE.format(difference=difference), encoding="utf-8")
        (known / "java-build-tool.md").write_text("".join(f"## {name}\n" for name in headings), encoding="utf-8")
        return {"commands": commands, "known": known}

    def test_reference_on_both_sides_has_no_mismatches(self):
        failures, output = self.run_compare(REFERENCE)
        self.assertEqual(failures, [])
        self.assertIn("java-build-tool: 10 cases, 0 mismatches\n", output)

    def test_a_wrong_result_names_the_fixture(self):
        candidate = self.stub(HELP + """print('{"tool":"maven"}')\n""")
        failures, output = self.run_compare(candidate, name="java-build-tool")
        self.assertIn("java-build-tool/build.gradle", failures)
        self.assertNotIn("java-build-tool/pom.xml", failures)
        self.assertIn("java-build-tool/build.gradle", output)

    def test_a_changed_exit_code_or_stderr_alone_is_a_mismatch(self):
        for change in (
            "sys.stderr.buffer.write(result.stderr)\nraise SystemExit(result.returncode + 1)\n",
            'sys.stderr.buffer.write(result.stderr + b"x")\nraise SystemExit(result.returncode)\n',
        ):
            with self.subTest(change=change):
                failures, _ = self.run_compare(self.stub(FORWARD + change), name="java-build-tool")
                self.assertEqual(len(failures), 10)

    def test_a_difference_that_no_longer_happens_fails(self):
        failures, output = self.run_compare(REFERENCE, **self.fixtures("Stated"))
        self.assertEqual(failures, ["java-build-tool/maven"])
        self.assertIn("unused difference", output)

    def test_a_named_difference_is_accepted_only_under_an_existing_heading(self):
        options = self.fixtures("Stated")
        candidate = self.stub(HELP + "print('other')\n")
        self.assertEqual(self.run_compare(candidate, **options)[0], [])
        (options["known"] / "java-build-tool.md").write_text("## Another\n", encoding="utf-8")
        failures, output = self.run_compare(candidate, **options)
        self.assertEqual(failures, ["java-build-tool/maven"])
        self.assertIn("no heading", output)

    def test_a_reference_traceback_is_a_mismatch(self):
        options = self.fixtures()
        original = compare_commands.REFERENCE
        self.addCleanup(setattr, compare_commands, "REFERENCE", original)
        compare_commands.REFERENCE = self.stub(HELP + 'raise RuntimeError("boom")\n')
        failures, output = self.run_compare(compare_commands.REFERENCE, **options)
        self.assertEqual(failures, ["java-build-tool/maven"])
        self.assertIn("traceback", output)

    def test_fixtures_of_an_unregistered_command_fail(self):
        failures, output = self.run_compare(REFERENCE, **self.fixtures(module="no_such_command"))
        self.assertEqual(failures, ["no-such-command"])
        self.assertIn("not a registered command", output)

    def test_a_command_without_fixtures_fails(self):
        failures, _ = self.run_compare(REFERENCE, name="no-such-command")
        self.assertEqual(failures, ["no-such-command"])


if __name__ == "__main__":
    unittest.main()
