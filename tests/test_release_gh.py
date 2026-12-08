from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from ci_kit.release.errors import NothingToRelease, ReleaseError
from ci_kit.release.gh import Gh
from release_test_support import FakeGh, GitRepo


def completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(["gh"], returncode, stdout=stdout, stderr=stderr)


class ReleaseGhTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("ci_kit.release.gh.subprocess.run")
        self.run = patcher.start()
        self.addCleanup(patcher.stop)
        self.run.return_value = completed(stdout="{}")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def test_get_substitutes_the_repository_and_parses_json(self):
        run = self.run
        run.return_value = completed(stdout='{"a": 1}')
        self.assertEqual(Gh("acme/widget").api("GET", "repos/{repository}/pulls"), {"a": 1})
        self.assertEqual(run.call_args.args[0], ["gh", "api", "--method", "GET", "repos/acme/widget/pulls"])

    def test_payload_is_sent_as_json_on_stdin(self):
        run = self.run
        Gh("acme/widget").api("POST", "repos/acme/widget/git/refs", {"ref": "refs/heads/release/1.5.0", "sha": "a" * 40})
        self.assertEqual(run.call_args.args[0], ["gh", "api", "--method", "POST", "repos/acme/widget/git/refs", "--input", "-"])
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"ref": "refs/heads/release/1.5.0", "sha": "a" * 40})

    def test_graphql_payload_is_the_request_body(self):
        run = self.run
        run.return_value = completed(stdout='{"data": {"enablePullRequestAutoMerge": {"clientMutationId": null}}}')
        payload = {"query": "mutation($id: ID!) { enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: MERGE}) { clientMutationId } }",
                   "variables": {"id": "PR_kwDO"}}
        result = Gh("acme/widget").api("POST", "graphql", payload)
        self.assertEqual(run.call_args.args[0], ["gh", "api", "--method", "POST", "graphql", "--input", "-"])
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), payload)
        self.assertEqual(result, {"data": {"enablePullRequestAutoMerge": {"clientMutationId": None}}})

    def test_graphql_errors_are_a_release_error(self):
        run = self.run
        run.return_value = completed(stdout='{"data": null, "errors": [{"message": "Pull request is in clean status"}]}')
        with self.assertRaisesRegex(ReleaseError, "POST graphql failed: Pull request is in clean status") as caught:
            Gh("acme/widget").api("POST", "graphql", {"query": "mutation { x }", "variables": {}})
        self.assertIsNone(caught.exception.status)

    def test_custom_token_env_becomes_gh_token(self):
        run = self.run
        with mock.patch.dict(os.environ, {"RELEASE_TOKEN": "app-token"}):
            Gh("acme/widget", token_env="RELEASE_TOKEN").api("GET", "repos/acme/widget")
        self.assertEqual(run.call_args.kwargs["env"]["GH_TOKEN"], "app-token")

    def test_unset_custom_token_env_is_refused(self):
        run = self.run
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ReleaseError, "RELEASE_TOKEN is not set"):
                Gh("acme/widget", token_env="RELEASE_TOKEN").api("GET", "repos/acme/widget")
        run.assert_not_called()

    def test_http_failure_carries_the_status(self):
        run = self.run
        for stderr, status in (("gh: Not Found (HTTP 404)\n", 404),
                               ("gh: Resource not accessible by integration (HTTP 403)\n", 403),
                               ("gh: Validation Failed (HTTP 422)\n", 422)):
            with self.subTest(status=status):
                run.return_value = completed(returncode=1, stdout='{"message": "x"}', stderr=stderr)
                with self.assertRaises(ReleaseError) as caught:
                    Gh("acme/widget").api("GET", "repos/{repository}/pulls/9")
                self.assertEqual(caught.exception.status, status)
                self.assertEqual(caught.exception.exit_code, 1)
                self.assertIn(f"GET repos/acme/widget/pulls/9 failed: HTTP {status}", str(caught.exception))

    def test_regression_guard_http_failure_keeps_the_api_error_detail(self):
        run = self.run
        answer = json.dumps({"message": "Validation Failed", "errors": [
            {"resource": "PullRequest", "code": "custom", "message": "A pull request already exists for acme:release/1.3.0."},
            {"resource": "PullRequest", "field": "base", "code": "invalid"}]})
        run.return_value = completed(returncode=1, stdout=answer, stderr="gh: Validation Failed (HTTP 422)\n")
        with self.assertRaises(ReleaseError) as caught:
            Gh("acme/widget").api("POST", "repos/acme/widget/pulls", {"title": "t"})
        self.assertEqual(str(caught.exception),
                         "gh api POST repos/acme/widget/pulls failed: HTTP 422: Validation Failed; "
                         "A pull request already exists for acme:release/1.3.0.; PullRequest base invalid")
        self.assertEqual(caught.exception.status, 422)

    def test_http_failure_detail_comes_from_stderr_when_the_answer_is_not_json(self):
        run = self.run
        run.return_value = completed(returncode=1, stdout="<html>",
                                     stderr="gh: Server Error (HTTP 502)\nupstream\n  timed   out\n")
        with self.assertRaises(ReleaseError) as caught:
            Gh("acme/widget").api("GET", "repos/acme/widget")
        self.assertEqual(str(caught.exception), "gh api GET repos/acme/widget failed: HTTP 502: Server Error; upstream; timed out")

    def test_http_failure_detail_is_one_bounded_line(self):
        run = self.run
        run.return_value = completed(returncode=1, stdout=json.dumps({"message": "x\n" * 500}), stderr="(HTTP 422)\n")
        with self.assertRaises(ReleaseError) as caught:
            Gh("acme/widget").api("GET", "repos/acme/widget")
        message = str(caught.exception)
        self.assertNotIn("\n", message)
        self.assertTrue(message.startswith("gh api GET repos/acme/widget failed: HTTP 422: x x"))
        self.assertLessEqual(len(message), len("gh api GET repos/acme/widget failed: HTTP 422: ") + 200)

    def test_failure_without_http_status_has_none(self):
        run = self.run
        run.return_value = completed(returncode=1, stderr="connection reset\n")
        with self.assertRaisesRegex(ReleaseError, "failed: connection reset") as caught:
            Gh("acme/widget").api("GET", "repos/acme/widget")
        self.assertIsNone(caught.exception.status)

    def test_timeout_is_a_release_error(self):
        run = self.run
        run.side_effect = subprocess.TimeoutExpired(["gh"], 60)
        with self.assertRaisesRegex(ReleaseError, "GET repos/acme/widget timed out"):
            Gh("acme/widget").api("GET", "repos/acme/widget")

    def test_empty_response_returns_none(self):
        run = self.run
        run.return_value = completed(stdout="")
        self.assertIsNone(Gh("acme/widget").api("DELETE", "repos/acme/widget/git/refs/heads/x"))

    def test_invalid_repository_method_and_path_are_refused(self):
        run = self.run
        with self.assertRaises(ReleaseError):
            Gh("acme")
        for method, path, payload in (("get", "repos/acme/widget", None), ("GET", "/repos/x", None),
                                      ("GET", "https://api.github.com/x", None), ("GET", "repos/acme/widget", {"a": 1})):
            with self.subTest(method=method, path=path), self.assertRaises(ReleaseError):
                Gh("acme/widget").api(method, path, payload)
        run.assert_not_called()

    def test_exit_codes(self):
        self.assertEqual((ReleaseError.exit_code, NothingToRelease.exit_code), (1, 3))
        self.assertTrue(issubclass(NothingToRelease, ReleaseError))
        self.assertIsNone(ReleaseError("x").status)

    def test_every_subpackage_is_listed_in_pyproject(self):
        packages = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["packages"]
        found = {".".join(p.parent.relative_to(ROOT / "tools").parts) for p in (ROOT / "tools/ci_kit").rglob("__init__.py")}
        self.assertEqual(set(packages), found)
        self.assertIn("ci_kit.release", packages)

    def test_fake_gh_records_calls_and_rejects_unexpected_ones(self):
        gh = FakeGh(responses={("GET", "repos/acme/widget/pulls"): [], ("POST", "graphql"): ReleaseError("boom", status=422)})
        self.assertEqual(gh.api("GET", "repos/{repository}/pulls"), [])
        with self.assertRaises(ReleaseError):
            gh.api("POST", "graphql", {"query": "q", "variables": {}})
        with self.assertRaisesRegex(AssertionError, "unexpected gh call GET repos/acme/widget/tags"):
            gh.api("GET", "repos/acme/widget/tags")
        self.assertEqual(gh.calls[:2], [("GET", "repos/acme/widget/pulls", None), ("POST", "graphql", {"query": "q", "variables": {}})])

    def test_git_repo_helper_builds_history(self):
        repo = GitRepo(Path(self.tmp))
        first = repo.commit("feat: a (#1)", files={"a.txt": "a"})
        repo.tag("v0.1.0")
        repo.switch("dev", start="main")
        fix = repo.commit("fix: b (#2)")
        repo.switch("main")
        picked = repo.cherry_pick(fix)
        merge = repo.merge("dev", "Merge dev")
        repo.set_origin_main()
        self.assertEqual(repo.git("rev-parse", "v0.1.0").strip(), first)
        self.assertIn(f"(cherry picked from commit {fix})", repo.git("log", "-1", "--format=%B", picked))
        self.assertEqual(repo.git("rev-parse", "refs/remotes/origin/main").strip(), merge)


class ReleaseGhDecodingTest(unittest.TestCase):
    def test_regression_guard_a_non_ascii_answer_is_read_as_utf8_under_an_ascii_locale(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "gh"
            answer = '{"title": "caf\u00e9"}'.encode()
            fake.write_text(f"#!{sys.executable}\nimport sys\nsys.stdout.buffer.write({answer!r})\n", encoding="utf-8")
            fake.chmod(0o755)
            code = (f"import sys; sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
                    "from ci_kit.release.gh import Gh\nprint(ascii(Gh('acme/widget').api('GET', 'repos/acme/widget')))")
            env = {**os.environ, "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}", "LC_ALL": "C", "PYTHONUTF8": "0"}
            result = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "{'title': 'caf\\xe9'}"), result.stderr)


if __name__ == "__main__":
    unittest.main()
