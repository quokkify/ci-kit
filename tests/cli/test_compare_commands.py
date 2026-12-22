import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_commands
from compare_commands import compare

HELP = 'import sys\nif "--help" in sys.argv:\n    print(f"usage: stub {sys.argv[1]} [-h]")\n    raise SystemExit\n'
# The reference of these tests, so that they need no command of the Python CLI. Stubs find it next to themselves.
BESIDE = '__import__("pathlib").Path(__file__).with_name("answer.py")'
ANSWER = 'import sys\nif sys.argv[1] != "java-build-tool":\n    raise SystemExit(2)\n' + HELP + """import pathlib
repo = pathlib.Path(sys.argv[sys.argv.index("--repo") + 1])
tool = "gradle" if (repo / "build.gradle").is_file() else "maven" if (repo / "pom.xml").is_file() else None
if tool is None:
    print("Could not detect Gradle or Maven", file=sys.stderr)
    raise SystemExit(2)
print('{"tool":"%s"}' % tool)
"""
FORWARD = (HELP + "import subprocess\n"
           'result = subprocess.run([sys.executable, ANSWER_PATH, *sys.argv[1:]], capture_output=True)\n'
           "sys.stdout.buffer.write(result.stdout)\n").replace("ANSWER_PATH", BESIDE)
THREE_CASES = """from compare_commands import Case

CASES = [Case(marker or "empty", ("--repo", "{repo}"), lambda repo, marker=marker: marker and (repo / marker).touch())
         for marker in ("pom.xml", "build.gradle", "")]
SHADOWS = []
"""
CASE = """from compare_commands import Case

CASES = [Case("maven", ("--repo", "{{repo}}"), lambda repo: (repo / "pom.xml").touch(), {difference!r})]
SHADOWS = []
"""
# A command needs a case without a difference. Its --format tells the stubs to answer like the reference.
PLAIN_CASE = 'CASES += [Case("plain", ("--repo", "{repo}", "--format", "json"), CASES[0].build)]\n'
PLAIN = (HELP + "import subprocess\n"
         'if "--format" in sys.argv:\n'
         '    raise SystemExit(subprocess.run([sys.executable, ANSWER_PATH, *sys.argv[1:]]).returncode)\n').replace("ANSWER_PATH", BESIDE)


class CompareCommandsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        answer = self.directory / "answer.py"
        answer.write_text(ANSWER, encoding="utf-8")
        self.addCleanup(setattr, compare_commands, "REFERENCE", compare_commands.REFERENCE)
        compare_commands.REFERENCE = self.reference = [sys.executable, str(answer)]

    def stub(self, source):
        path = self.directory / "stub.py"
        path.write_text(source, encoding="utf-8")
        return [sys.executable, str(path)]

    def run_compare(self, candidate, **options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            failures = compare(candidate, **options)
        return failures, output.getvalue()

    def fixtures(self, difference="", module="java_build_tool", headings=("Stated",), plain=True):
        commands = self.directory / "commands"
        known = self.directory / "known"
        commands.mkdir()
        known.mkdir()
        source = CASE.format(difference=difference) + (PLAIN_CASE if difference and plain else "")
        (commands / f"{module}.py").write_text(source, encoding="utf-8")
        (known / "java-build-tool.md").write_text("".join(f"## {name}\n" for name in headings), encoding="utf-8")
        return {"commands": commands, "known": known}

    def three_cases(self):
        options = self.fixtures()
        (options["commands"] / "java_build_tool.py").write_text(THREE_CASES, encoding="utf-8")
        return {**options, "name": "java-build-tool"}

    def test_reference_on_both_sides_has_no_mismatches(self):
        failures, output = self.run_compare(self.reference, name="java-build-tool", **self.fixtures())
        self.assertEqual(failures, [])
        self.assertIn("java-build-tool: 1 cases, 0 mismatches\n", output)

    def test_a_wrong_result_names_the_fixture(self):
        candidate = self.stub(HELP + """print('{"tool":"maven"}')\n""")
        failures, output = self.run_compare(candidate, **self.three_cases())
        self.assertIn("java-build-tool/build.gradle", failures)
        self.assertNotIn("java-build-tool/pom.xml", failures)
        self.assertIn("java-build-tool/build.gradle", output)

    def test_a_changed_exit_code_or_stderr_alone_is_a_mismatch(self):
        options = self.three_cases()
        for change in (
            "sys.stderr.buffer.write(result.stderr)\nraise SystemExit((result.returncode + 1) % 3)\n",
            'sys.stderr.buffer.write(result.stderr + b"x")\nraise SystemExit(result.returncode)\n',
        ):
            with self.subTest(change=change):
                failures, _ = self.run_compare(self.stub(FORWARD + change), **options)
                self.assertEqual(len(failures), 3)

    def test_a_difference_that_no_longer_happens_fails(self):
        failures, output = self.run_compare(self.reference, name="java-build-tool", **self.fixtures("Stated"))
        self.assertEqual(failures, ["java-build-tool/maven"])
        self.assertIn("unused difference", output)

    def test_a_named_difference_is_accepted_only_under_an_existing_heading(self):
        options = self.fixtures("Stated")
        candidate = self.stub(PLAIN + "print('other')\n")
        options["name"] = "java-build-tool"
        self.assertEqual(self.run_compare(candidate, **options)[0], [])
        (options["known"] / "java-build-tool.md").write_text("## Another\n", encoding="utf-8")
        failures, output = self.run_compare(candidate, **options)
        self.assertEqual(failures, ["java-build-tool/maven"])
        self.assertIn("no heading", output)

    def test_a_reference_traceback_is_a_mismatch(self):
        options = self.fixtures()
        compare_commands.REFERENCE = self.stub(HELP + 'raise RuntimeError("boom")\n')
        failures, output = self.run_compare(compare_commands.REFERENCE, name="java-build-tool", **options)
        self.assertEqual(failures, ["java-build-tool/maven"])
        self.assertIn("traceback", output)

    def test_a_crash_is_not_an_accepted_difference(self):
        options = self.fixtures("Stated")
        stub = self.directory / "stub.mjs"
        forward = (
            'import { spawnSync } from "node:child_process";\n'
            'if (process.argv.includes("--help")) console.log("Usage: stub java-build-tool [options]");\n'
            'else if (process.argv.includes("--format")) process.exitCode = spawnSync('
            f'{json.dumps(sys.executable)}, [{json.dumps(self.reference[1])}, ...process.argv.slice(2)], '
            '{stdio: "inherit"}).status;\n'
        )
        for crash in (
            'throw new TypeError("boom");',
            'console.error(new TypeError("boom"));',
            'process.kill(process.pid, "SIGKILL");',
            'console.error("Command execution failed"); process.exitCode = 1;',
            'console.error("Invalid command outcome"); process.exitCode = 2;',
            'console.error("Could not complete the command"); process.exitCode = 1;',
            'console.error("out of contract"); process.exitCode = 7;',
            'console.log("out of contract"); process.exitCode = 13;',
            'process.exitCode = 0;',
            'process.exitCode = 2;',
        ):
            with self.subTest(crash=crash):
                stub.write_text(f"{forward}else {{ {crash} }}\n", encoding="utf-8")
                candidate = [shutil.which("node"), str(stub)]
                failures, output = self.run_compare(candidate, name="java-build-tool", **options)
                self.assertEqual(failures, ["java-build-tool/maven"])
                self.assertIn("candidate crashed", output)

    def test_a_command_with_no_cases_fails(self):
        options = self.fixtures()
        (options["commands"] / "java_build_tool.py").write_text("CASES = []\nSHADOWS = []\n", encoding="utf-8")
        failures, output = self.run_compare(self.reference, name="java-build-tool", **options)
        self.assertEqual(failures, ["java-build-tool"])
        self.assertIn("no cases", output)

    def test_a_command_without_a_python_version_is_not_compared(self):
        options = self.fixtures()
        (options["commands"] / "java_build_tool.py").write_text("SHADOWS = []\n", encoding="utf-8")
        compare_commands.REFERENCE = [sys.executable, "-c", "raise SystemExit(2)"]
        failures, output = self.run_compare(self.stub(HELP), name="java-build-tool", **options)
        self.assertEqual(failures, [])
        self.assertIn("no Python version to compare with", output)

    def test_a_python_command_without_cases_fails(self):
        options = self.fixtures()
        (options["commands"] / "java_build_tool.py").write_text("CASE = []\nSHADOWS = []\n", encoding="utf-8")
        failures, output = self.run_compare(self.reference, name="java-build-tool", **options)
        self.assertEqual(failures, ["java-build-tool"])
        self.assertIn("has no CASES", output)

    def test_a_command_with_only_differences_fails(self):
        options = self.fixtures("Stated", plain=False)
        candidate = self.stub(HELP + "print('other')\n")
        failures, output = self.run_compare(candidate, name="java-build-tool", **options)
        self.assertEqual(failures, ["java-build-tool"])
        self.assertIn("no cases without a difference", output)

    def test_fixtures_of_an_unregistered_command_fail(self):
        options = self.fixtures(module="no_such_command")
        failures, output = self.run_compare(self.reference, name="no-such-command", **options)
        self.assertEqual(failures, ["no-such-command"])
        self.assertIn("not a registered command", output)

    def test_a_broken_fixture_is_named_and_the_others_still_run(self):
        options = self.fixtures()
        (options["commands"] / "java_build_tool.py").write_text("""from compare_commands import Case

CASES = [Case("broken", (), lambda repo: (repo / "no" / "such").touch()),
         Case("maven", ("--repo", "{repo}"), lambda repo: (repo / "pom.xml").touch())]
SHADOWS = []
""", encoding="utf-8")
        failures, output = self.run_compare(self.reference, name="java-build-tool", **options)
        self.assertEqual(failures, ["java-build-tool/broken"])
        self.assertIn("FileNotFoundError", output)
        self.assertIn("java-build-tool: 2 cases, 1 mismatches\n", output)

    def file_fixtures(self, difference="", code=None, files=("log", "new")):
        options = self.fixtures()
        (options["commands"] / "java_build_tool.py").write_text(f"""from compare_commands import Case

def build(repo):
    (repo / "pom.xml").touch()
    (repo / "log").write_text("start\\n")

CASES = [Case("case", ("--repo", "{{repo}}", "--format", "json"), build, {difference!r}, files={files!r},
              env={{"EXTRA": "from the case"}}, code={code!r}),
         Case("plain", ("--repo", "{{repo}}"), build)]
SHADOWS = []
""", encoding="utf-8")
        options["name"] = "java-build-tool"
        return options

    def writer(self, body, code="result.returncode"):
        """A reference or candidate that answers like the reference and then changes the fixture."""
        return (HELP + "import os, pathlib, subprocess\n"
                'result = subprocess.run([sys.executable, ANSWER_PATH, *sys.argv[1:]], capture_output=True)\n'
                "sys.stdout.buffer.write(result.stdout)\n"
                'repo = pathlib.Path(sys.argv[sys.argv.index("--repo") + 1])\n'
                'log, new = repo / "log", repo / "new"\n'
                f"if 'json' in sys.argv:\n    {body}\nraise SystemExit({code})\n").replace("ANSWER_PATH", BESIDE)

    def use_reference(self, source):
        path = self.directory / "reference.py"
        path.write_text(source, encoding="utf-8")
        compare_commands.REFERENCE = [sys.executable, str(path)]

    def test_files_and_environment_are_compared_in_a_fresh_fixture(self):
        append = 'log.open("a").write(os.environ["EXTRA"]); new.write_text("made")'
        self.use_reference(self.writer(append))
        options = self.file_fixtures()
        self.assertEqual(self.run_compare(self.stub(self.writer(append)), **options)[0], [])
        for name, body in (
            ("another byte", 'log.open("a").write("from the casE"); new.write_text("made")'),
            ("not created", 'log.open("a").write(os.environ["EXTRA"])'),
        ):
            with self.subTest(name):
                failures, output = self.run_compare(self.stub(self.writer(body)), **options)
                self.assertEqual(failures, ["java-build-tool/case"])
                self.assertIn("files", output)

    def test_an_empty_file_is_not_a_missing_one(self):
        self.use_reference(self.writer("new.touch()"))
        options = self.file_fixtures()
        failures, output = self.run_compare(self.stub(self.writer("pass")), **options)
        self.assertEqual(failures, ["java-build-tool/case"])
        self.assertIn("files", output)

    def test_a_path_that_the_reference_does_not_have_is_a_problem(self):
        self.use_reference(self.writer("pass"))
        options = self.file_fixtures(files=("lgo",))
        failures, output = self.run_compare(self.stub(self.writer('log.write_text("other")')), **options)
        self.assertEqual(failures, ["java-build-tool/case"])
        self.assertIn("none of the files", output)

    def test_files_are_compared_for_a_case_with_a_difference(self):
        append = 'log.open("a").write("x")'
        self.use_reference(self.writer(append))
        options = self.file_fixtures("Stated")
        self.assertEqual(self.run_compare(self.stub(self.writer(append + '; print("other")')), **options)[0], [])
        failures, output = self.run_compare(self.stub(self.writer('print("other")')), **options)
        self.assertEqual(failures, ["java-build-tool/case"])
        self.assertIn("files", output)

    def test_a_candidate_with_another_exit_code_than_the_named_one_fails(self):
        def exits(code):
            return f'{code} if "json" in sys.argv else result.returncode'

        self.use_reference(self.writer("pass", code=exits(1)))
        options = self.file_fixtures("Stated", code=1)
        self.assertEqual(self.run_compare(self.stub(self.writer('print("other")', code=exits(1))), **options)[0], [])
        failures, output = self.run_compare(self.stub(self.writer('print("other")', code=exits(0))), **options)
        self.assertEqual(failures, ["java-build-tool/case"])
        self.assertIn("exit code 0 instead of 1", output)

    def test_a_registered_command_without_fixtures_fails_a_full_run(self):
        listing = "Commands:\\n  junit\\n  java-build-tool [options]  Preview\\n  other [options]\\n  help [command]"
        candidate = self.stub(f"""import subprocess, sys
if sys.argv[1:] == ["--help"]:
    print("Usage: stub\\n\\n{listing}")
elif "--help" in sys.argv:
    print("usage: stub java-build-tool [-h]")
else:
    raise SystemExit(subprocess.run([sys.executable, {BESIDE}, *sys.argv[1:]]).returncode)
""")
        failures, output = self.run_compare(candidate, **self.fixtures())
        self.assertEqual(failures, ["other"])
        self.assertIn("without a fixture module", output)

    def test_a_command_without_fixtures_fails(self):
        failures, _ = self.run_compare(self.reference, name="no-such-command")
        self.assertEqual(failures, ["no-such-command"])


if __name__ == "__main__":
    unittest.main()
