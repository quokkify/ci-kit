from __future__ import annotations

import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from ci_kit.cli import main
from ci_kit.release.errors import ReleaseError

BASE = ["--repo", ".", "--repository", "acme/widget"]
SHA = "a" * 40


class ReleaseCliTest(unittest.TestCase):
    def setUp(self):
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop("GITHUB_ACTIONS", None)
        self.config = mock.patch("ci_kit.release.config.load_config").start()
        self.addCleanup(mock.patch.stopall)
        self.commands = {}
        for module, name in (("flow", "cut"), ("flow", "refresh"), ("flow", "guard"), ("flow", "tag"),
                             ("back_merge", "back_merge")):
            patched = mock.patch(f"ci_kit.release.{module}.{name}", return_value=0).start()
            self.commands[name] = patched

    def test_release_cut_passes_parsed_options(self):
        code = main(["release", "cut", *BASE, "--ref", "refs/heads/dev", "--bump", "minor", "--version", "", "--dry-run"])
        self.assertEqual(code, 0)
        kwargs = self.commands["cut"].call_args.kwargs
        self.assertEqual((kwargs["ref"], kwargs["bump"], kwargs["version"], kwargs["dry_run"]), ("refs/heads/dev", "minor", None, True))

    def test_release_cut_defaults(self):
        main(["release", "cut", *BASE, "--ref", "refs/heads/dev"])
        kwargs = self.commands["cut"].call_args.kwargs
        self.assertEqual((kwargs["bump"], kwargs["version"], kwargs["dry_run"]), ("auto", None, False))

    def test_release_cut_passes_explicit_version(self):
        main(["release", "cut", *BASE, "--ref", "refs/heads/dev", "--version", "2.0.0"])
        self.assertEqual(self.commands["cut"].call_args.kwargs["version"], "2.0.0")

    def test_release_exit_codes_propagate(self):
        for returned in (3, 1):
            self.commands["cut"].return_value = returned
            self.assertEqual(main(["release", "cut", *BASE, "--ref", "refs/heads/dev"]), returned)

    def test_release_rejects_unknown_bump(self):
        with self.assertRaises(SystemExit) as caught, redirect_stderr(io.StringIO()):
            main(["release", "cut", *BASE, "--ref", "refs/heads/dev", "--bump", "huge"])
        self.assertEqual(caught.exception.code, 2)

    def test_release_lists_its_commands(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()) as out:
            main(["release", "--help"])
        for name in ("cut", "refresh", "guard", "tag", "back-merge"):
            self.assertIn(name, out.getvalue())
        self.assertIn("cut a release branch from dev", out.getvalue())

    def test_release_refresh_passes_ref(self):
        main(["release", "refresh", *BASE, "--ref", "refs/heads/release/1.3.0"])
        self.assertEqual(self.commands["refresh"].call_args.kwargs["ref"], "refs/heads/release/1.3.0")

    def test_release_guard_passes_head(self):
        main(["release", "guard", *BASE, "--head-ref", "release/1.3.0", "--head-repository", "acme/widget"])
        kwargs = self.commands["guard"].call_args.kwargs
        self.assertEqual((kwargs["head_ref"], kwargs["head_repository"]), ("release/1.3.0", "acme/widget"))

    def test_release_tag_passes_sha(self):
        main(["release", "tag", *BASE, "--sha", SHA])
        self.assertEqual(self.commands["tag"].call_args.kwargs["sha"], SHA)

    def test_release_back_merge_parses_timeout(self):
        main(["release", "back-merge", *BASE, "--tag", "v1.3.0", "--sha", SHA, "--timeout-minutes", "45"])
        kwargs = self.commands["back_merge"].call_args.kwargs
        self.assertEqual((kwargs["tag"], kwargs["sha"], kwargs["timeout_minutes"]), ("v1.3.0", SHA, 45))

    def test_release_back_merge_default_timeout(self):
        main(["release", "back-merge", *BASE, "--tag", "v1.3.0", "--sha", SHA])
        self.assertEqual(self.commands["back_merge"].call_args.kwargs["timeout_minutes"], 45)

    def test_run_carries_repository_and_outputs(self):
        main(["release", "tag", *BASE, "--sha", SHA, "--github-output", "out.txt", "--summary", "sum.md"])
        run = self.commands["tag"].call_args.args[0]
        self.assertEqual(run.repository, "acme/widget")
        self.assertEqual(run.repo, Path(".").resolve())
        self.assertEqual((run.github_output, run.step_summary), (Path("out.txt"), Path("sum.md")))
        self.assertRegex(run.today, r"^\d{4}-\d{2}-\d{2}$")
        self.assertIs(run.config, self.config.return_value)

    def test_run_outputs_default_to_none(self):
        main(["release", "tag", *BASE, "--sha", SHA])
        run = self.commands["tag"].call_args.args[0]
        self.assertEqual((run.github_output, run.step_summary), (None, None))

    def test_missing_required_option_exits_2(self):
        with self.assertRaises(SystemExit) as caught, redirect_stderr(io.StringIO()):
            main(["release", "tag", *BASE])
        self.assertEqual(caught.exception.code, 2)

    def test_invalid_declaration_is_reported_not_raised(self):
        self.config.side_effect = ReleaseError("bad")
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["release", "tag", *BASE, "--sha", SHA]), 1)
        self.assertIn("bad", err.getvalue())
        self.commands["tag"].assert_not_called()

    def test_invalid_repository_is_reported_not_raised(self):
        with redirect_stderr(io.StringIO()) as err:
            code = main(["release", "tag", "--repo", ".", "--repository", "bad", "--sha", SHA])
        self.assertEqual(code, 1)
        self.assertTrue(err.getvalue().strip())
        self.commands["tag"].assert_not_called()

    def test_existing_commands_are_unchanged(self):
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as err:
            main(["nope"])
        for name in ("plan", "doctor", "update", "add", "gate", "release"):
            self.assertIn(name, err.getvalue())


class ReleaseModuleImportTest(unittest.TestCase):
    def test_release_modules_do_not_import_the_cli(self):
        code = ("import sys\nimport ci_kit.release.flow, ci_kit.release.back_merge\n"
                "print('ci_kit.cli' in sys.modules)")
        env = {**os.environ, "PYTHONPATH": str(TOOLS)}
        result = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "False"), result.stderr)


if __name__ == "__main__":
    unittest.main()
