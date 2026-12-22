from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
from email.message import Message
from collections import deque
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("reconcile_ruleset", ROOT / "scripts/reconcile_ruleset.py")
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
sys.path.insert(0, str(ROOT / "tools"))

from ci_kit.release import branch_model  # noqa: E402


_ABSENT = object()


class FakeClient:
    def __init__(self, responses: dict[tuple[str, str], object]):
        self.responses = responses
        self.calls: list[tuple[str, str, object | None]] = []

    def request(self, method: str, path: str, payload: object | None = None) -> object:
        self.calls.append((method, path, payload))
        response = self.responses.get((method, path))
        if isinstance(response, deque):
            if not response:
                raise AssertionError(f"no queued response for {method} {path}")
            response = response.popleft()
        if isinstance(response, Exception):
            raise response
        return response


class RulesetReconcilerTests(TestCase):
    @staticmethod
    def _validate_ruleset_request(payload: object, schema: dict[str, Any], method: str) -> None:
        """Validate a complete captured body against the extracted API schema."""
        root = dict(schema[method.lower()])
        root["components"] = schema["components"]
        errors = sorted(Draft202012Validator(root).iter_errors(payload), key=lambda error: list(error.path))
        if errors:
            raise AssertionError("; ".join(error.message for error in errors))

    def test_complete_post_and_put_bodies_match_pinned_github_schema(self) -> None:
        schema_path = ROOT / "tests/fixtures/github_ruleset_request_schema_2022-11-28.json"
        schema = json.loads(schema_path.read_text())
        client = self._client()
        desired = module.build_desired(
            module.managed_name("acme", "widgets"), "main", ["gitleaks"], "evaluate", "errors"
        )
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **desired}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "evaluate", False, "errors")
        existing = [{"id": 7, "name": desired["name"]}]
        update_client = self._client(existing)
        detail = {"id": 7, **desired, "enforcement": "active"}
        update_client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail])
        update_client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        update_client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, {"id": 7, **desired}])
        module.reconcile(update_client, "acme/widgets", "main", ["gitleaks"], "abc", "evaluate", False, "errors")
        captured = {
            "POST": next(call[2] for call in client.calls if call[0] == "POST"),
            "PUT": next(call[2] for call in update_client.calls if call[0] == "PUT"),
        }
        for method, body in captured.items():
            with self.subTest(method=method):
                self._validate_ruleset_request(body, schema, method)
        for key, checks in self.PROFILE_CHECKS.items():
            with self.subTest(profile=key):
                profile_client = self._client(contexts=["Validate", branch_model.GUARD_CONTEXT])
                body = module.build_profile_desired(key, checks, "active", approvals=0)
                profile_client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 9, **body}
                profile_client.responses[("GET", "/repos/acme/widgets/rulesets/9")] = {"id": 9, **body}
                module.reconcile(profile_client, "acme/widgets", "", checks, "abc", "active", False,
                                 profile=key, approvals=0)
                posted = next(call[2] for call in profile_client.calls if call[0] == "POST")
                self._validate_ruleset_request(posted, schema, "POST")

    def test_pinned_github_schema_rejects_invalid_complete_bodies(self) -> None:
        schema = json.loads((ROOT / "tests/fixtures/github_ruleset_request_schema_2022-11-28.json").read_text())
        payload = module.build_desired(
            module.managed_name("acme", "widgets"), "main", ["gitleaks"], "evaluate", "errors"
        )
        invalid = []
        unsupported = json.loads(json.dumps(payload))
        unsupported["rules"][0]["type"] = "not_a_github_rule"
        invalid.append(("unsupported rule type", unsupported))
        for parameter in (
            "required_approving_review_count", "dismiss_stale_reviews_on_push",
            "require_code_owner_review", "require_last_push_approval",
            "required_review_thread_resolution",
        ):
            missing = json.loads(json.dumps(payload))
            del missing["rules"][2]["parameters"][parameter]
            invalid.append((f"missing {parameter}", missing))
        for threshold in ("critical", 1):
            bad_threshold = json.loads(json.dumps(payload))
            bad_threshold["rules"][-1]["parameters"]["code_scanning_tools"][0]["alerts_threshold"] = threshold
            invalid.append((f"invalid threshold {threshold!r}", bad_threshold))
        for integration_id in (None, "123"):
            bad_integration = json.loads(json.dumps(payload))
            bad_integration["rules"][3]["parameters"]["required_status_checks"][0]["integration_id"] = integration_id
            invalid.append((f"invalid integration_id {integration_id!r}", bad_integration))
        for path, value in (
            (("rules", 2, "parameters", "required_approving_review_count"), "1"),
            (("rules", 3, "parameters", "strict_required_status_checks_policy"), "true"),
            (("conditions", "ref_name", "include"), "refs/heads/main"),
        ):
            bad_type = json.loads(json.dumps(payload))
            target = bad_type
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            invalid.append((f"invalid type at {path}", bad_type))
        bad_merge_method = module.build_profile_desired("main", ["Validate", branch_model.GUARD_CONTEXT], "active")
        bad_merge_method["rules"][2]["parameters"]["allowed_merge_methods"] = ["fast-forward"]
        invalid.append(("invalid allowed_merge_methods", bad_merge_method))
        bad_update = module.build_profile_desired("tags", [], "active")
        bad_update["rules"][1]["parameters"] = {}
        invalid.append(("update rule without update_allows_fetch_and_merge", bad_update))
        for label, candidate in invalid:
            with self.subTest(case=label):
                with self.assertRaises(AssertionError):
                    self._validate_ruleset_request(candidate, schema, "POST")

    def _client(self, existing: object = [], *, contexts: list[str] | None = None) -> FakeClient:
        return FakeClient({
            ("GET", "/repos/acme/widgets/commits/abc/check-runs?per_page=100&page=1"): {
                "check_runs": [{"name": name} for name in (contexts or ["gitleaks", "codeql"])],
            },
            ("GET", "/repos/acme/widgets/commits/abc/statuses?per_page=100&page=1"): [],
            ("GET", "/repos/acme/widgets/rulesets?includes_parents=true&per_page=100&page=1"): existing,
        })

    def test_dry_run_preflights_context_and_makes_no_mutation(self) -> None:
        client = self._client()
        result = module.reconcile(client, "acme/widgets", "main", ["gitleaks", "codeql"], "abc", "evaluate", True)
        self.assertTrue(result["dry_run"])
        self.assertNotIn("POST", {call[0] for call in client.calls})
        self.assertNotIn("PUT", {call[0] for call in client.calls})

    def test_missing_context_fails_before_ruleset_lookup_or_mutation(self) -> None:
        client = self._client(contexts=["gitleaks"])
        with self.assertRaisesRegex(module.ReconcileError, "codeql"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks", "codeql"], "abc", "active", False)
        self.assertEqual([call[0] for call in client.calls], ["GET", "GET"])

    def test_create_then_readback(self) -> None:
        client = self._client()
        desired = module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None)
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **desired}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        result = module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertEqual(result["action"], "create")
        self.assertTrue(result["matches"])
        self.assertEqual(len([call for call in client.calls if call[0] == "POST"]), 1)

    def test_create_then_idempotent_repeat_uses_realistic_list_and_detail_shapes(self) -> None:
        name = module.managed_name("acme", "widgets")
        desired = module.build_desired(name, "main", ["gitleaks"], "active", None)
        summary = {"id": 7, "name": name, "target": "branch", "enforcement": "active"}
        detail = {
            "id": 7, "node_id": "R_7", "name": name, "target": "branch", "enforcement": "active",
            "conditions": desired["conditions"], "rules": desired["rules"],
            "source": "acme/widgets", "source_type": "Repository", "bypass_actors": [],
            "current_user_can_bypass": True, "_links": {"self": {"href": "https://example.test"}},
        }
        client = self._client()
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **detail}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, detail])
        client.responses[("GET", "/repos/acme/widgets/rulesets?includes_parents=true&per_page=100&page=1")] = deque([[ ], [summary]])
        first = module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        second = module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertEqual(first["action"], "create")
        self.assertEqual(second["action"], "noop")
        self.assertTrue(second["matches"])
        self.assertEqual(len([call for call in client.calls if call[0] == "POST"]), 1)
        self.assertEqual(len([call for call in client.calls if call[0] == "PUT"]), 0)

    def test_update_preserves_unmanaged_rule_parameters(self) -> None:
        existing = [{"id": 7, "name": module.managed_name("acme", "widgets")}]
        client = self._client(existing)
        desired = module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None)
        detail = {"id": 7, **module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "evaluate", None), "rules": [{"type": "deletion"}, {"type": "merge_queue", "parameters": {"method": "ALLGREEN", "timeout": 60}}]}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail])
        updated = {"id": 7, **desired, "rules": desired["rules"] + [{"type": "merge_queue", "parameters": {"method": "ALLGREEN", "timeout": 60}}]}
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = updated
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, updated])
        result = module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertEqual(result["action"], "update")
        self.assertTrue(result["matches"])
        self.assertIn({"type": "merge_queue", "parameters": {"method": "ALLGREEN", "timeout": 60}}, result["desired"]["rules"])

    def test_only_the_ruleset_with_the_managed_name_is_updated(self) -> None:
        name = module.managed_name("acme", "widgets")
        desired = module.build_desired(name, "main", ["gitleaks"], "active", None)
        foreign = {"id": 3, "name": "main"}
        client = self._client([foreign, {"id": 7, "name": name}])
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque(
            [{"id": 7, **desired, "enforcement": "evaluate"}, {"id": 7, **desired}])
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = {"id": 7}
        module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertEqual([path for method, path, _ in client.calls if method == "PUT"],
                         ["/repos/acme/widgets/rulesets/7"])

        client = self._client([foreign])
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **desired}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertEqual([method for method, _, _ in client.calls if method != "GET"], ["POST"])

    def test_list_order_inside_an_unmanaged_rule_is_not_a_mismatch(self) -> None:
        name = module.managed_name("acme", "widgets")
        desired = module.build_desired(name, "main", ["gitleaks"], "active", None)

        def detail(tools: list[str]) -> dict[str, Any]:
            rule = {"type": "operator_rule", "parameters": {"tools": tools}}
            return {"id": 7, **desired, "rules": desired["rules"] + [rule]}

        client = self._client([{"id": 7, "name": name}])
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque(
            [{**detail(["a", "b"]), "enforcement": "evaluate"}, detail(["b", "a"])])
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = {"id": 7}
        result = module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertTrue(result["matches"])

    def test_unknown_rule_parameter_readback_mismatch_fails_closed(self) -> None:
        existing = [{"id": 7, "name": module.managed_name("acme", "widgets")}]
        client = self._client(existing)
        detail = {"id": 7, **module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None), "rules": [{"type": "deletion"}, {"type": "merge_queue", "parameters": {"method": "ALLGREEN", "timeout": 60}}]}
        mismatched = {"id": 7, **module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None), "rules": [{"type": "deletion"}, {"type": "merge_queue", "parameters": {"method": "HEADGREEN", "timeout": 5}}]}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, mismatched])
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = {"id": 7}
        with self.assertRaisesRegex(module.ReconcileError, "readback mismatch"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)

    def test_check_runs_later_page_is_required_before_mutation(self) -> None:
        client = self._client()
        client.responses[("GET", "/repos/acme/widgets/commits/abc/check-runs?per_page=100&page=1")] = {"total_count": 101, "check_runs": [{"name": "gitleaks"}] * 100}
        client.responses[("GET", "/repos/acme/widgets/commits/abc/check-runs?per_page=100&page=2")] = {"total_count": 101, "check_runs": [{"name": "CodeQL"}]}
        client.responses[("GET", "/repos/acme/widgets/commits/abc/statuses?per_page=100&page=1")] = []
        result = module.reconcile(client, "acme/widgets", "main", ["CodeQL"], "abc", "active", True)
        self.assertTrue(result["dry_run"])
        self.assertNotIn("POST", {call[0] for call in client.calls})

    def test_incomplete_check_runs_fails_before_mutation(self) -> None:
        client = self._client()
        client.responses[("GET", "/repos/acme/widgets/commits/abc/check-runs?per_page=100&page=1")] = {"total_count": 101, "check_runs": [{"name": "gitleaks"}] * 100}
        client.responses[("GET", "/repos/acme/widgets/commits/abc/check-runs?per_page=100&page=2")] = {"total_count": 101, "check_runs": []}
        with self.assertRaisesRegex(module.ReconcileError, "incomplete"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertNotIn("POST", {call[0] for call in client.calls})

    def test_help_describes_evaluate_mutation_and_dry_run_safety(self) -> None:
        help_text = module.parser().format_help()
        self.assertIn("Explicitly promote", help_text)
        self.assertNotIn("never changes GitHub", help_text)

    def test_active_mode_requires_explicit_flag_and_missing_token_returns_two(self) -> None:
        with self.assertRaises(SystemExit) as active:
            module.main(["--repo", "acme/widgets", "--check", "gitleaks", "--mode", "active"])
        self.assertEqual(active.exception.code, 2)
        with patch.dict(os.environ, {}, clear=True), patch("sys.stderr", new_callable=io.StringIO) as stderr:
            code = module.main(["--repo", "acme/widgets", "--check", "gitleaks"])
        self.assertEqual(code, 2)
        self.assertIn("ERROR: set GH_TOKEN or GITHUB_TOKEN", stderr.getvalue())

    def test_malformed_unmanaged_rules_fail_before_mutation(self) -> None:
        existing = [{"id": 7, "name": module.managed_name("acme", "widgets")}]
        client = self._client(existing)
        detail = {
            "id": 7,
            **module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "evaluate", None),
            "rules": [{"type": "deletion"}, {"type": "merge_queue", "parameters": "broken"}],
        }
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = detail
        with self.assertRaisesRegex(module.ReconcileError, "malformed"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "evaluate", False)
        self.assertNotIn("POST", {call[0] for call in client.calls})
        self.assertNotIn("PUT", {call[0] for call in client.calls})

    def test_http_error_body_is_safely_truncated(self) -> None:
        from urllib.error import HTTPError

        body = io.BytesIO(b"x" * 3000)
        error = HTTPError("https://api.github.com", 422, "invalid", Message(), body)
        with patch.object(module, "urlopen", side_effect=error):
            with self.assertRaises(module.ReconcileError) as caught:
                module.GitHubClient("never-display-this-token").request("GET", "/repos/acme/widgets")
        message = str(caught.exception)
        self.assertIn("HTTP 422", message)
        self.assertLessEqual(len(message.split(": ", 1)[-1]), 2000)
        self.assertNotIn("never-display-this-token", message)

    def test_readback_mismatch_fails_closed(self) -> None:
        client = self._client()
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, "name": "wrong"}
        with self.assertRaisesRegex(module.ReconcileError, "readback mismatch"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)

    def test_payload_uses_github_ruleset_schema_and_explicit_defaults(self) -> None:
        desired = module.build_desired(
            module.managed_name("acme", "widgets"), "main", ["gitleaks"], "evaluate", "errors"
        )
        by_type = {rule["type"]: rule for rule in desired["rules"]}
        self.assertNotIn("required_code_scanning", by_type)
        tool = by_type["code_scanning"]["parameters"]["code_scanning_tools"][0]
        self.assertEqual(tool["alerts_threshold"], "errors")
        self.assertEqual(tool["security_alerts_threshold"], "high_or_higher")
        self.assertFalse(by_type["pull_request"]["parameters"]["required_review_thread_resolution"])
        self.assertEqual(
            by_type["required_status_checks"]["parameters"]["required_status_checks"],
            [{"context": "gitleaks"}],
        )

        # The outbound 2022-11-28 payload must not emit nullable
        # integration_id; the field is optional and, when present, integer.
        self.assertNotIn(
            "integration_id",
            by_type["required_status_checks"]["parameters"]["required_status_checks"][0],
        )

    def test_status_check_integration_id_mismatch_fails_closed(self) -> None:
        existing = [{"id": 7, "name": module.managed_name("acme", "widgets")}]
        client = self._client(existing)
        desired = module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None)
        detail = {"id": 7, **module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "evaluate", None)}
        mismatched = {"id": 7, **desired, "rules": [
            {**rule, "parameters": {
                **rule["parameters"],
                "required_status_checks": [{"context": "gitleaks", "integration_id": 12345}],
            }} if rule["type"] == "required_status_checks" else rule
            for rule in desired["rules"]
        ]}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, mismatched])
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = {"id": 7}
        self.assertNotEqual(module._policy_view(desired), module._policy_view(mismatched))
        with self.assertRaisesRegex(module.ReconcileError, "readback mismatch"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)

    def test_malformed_ruleset_response_is_rejected(self) -> None:
        client = self._client(existing={"not": "a list"})
        with self.assertRaisesRegex(module.ReconcileError, "expected a list"):
            module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "evaluate", False)

    PROFILE_CHECKS = {
        "dev": ["Validate"],
        "main": ["Validate", "Release guard / verify"],
        "release": [],
        "tags": [],
    }

    def test_profiles_match_the_design_table(self) -> None:
        expected = {
            "dev": ("ci-kit/flow/dev", "branch", "refs/heads/dev",
                    ["deletion", "non_fast_forward", "pull_request", "required_status_checks"]),
            "main": ("ci-kit/flow/main", "branch", "refs/heads/main",
                     ["deletion", "non_fast_forward", "pull_request", "required_status_checks"]),
            "release": ("ci-kit/flow/release", "branch", "refs/heads/release/**", ["non_fast_forward"]),
            "tags": ("ci-kit/flow/tags", "tag", "refs/tags/v*", ["deletion", "update"]),
        }
        self.assertEqual(set(branch_model.PROFILES), set(expected))
        for key, (name, target, include, rule_types) in expected.items():
            with self.subTest(profile=key):
                desired = module.build_profile_desired(key, self.PROFILE_CHECKS[key], "active", approvals=0)
                self.assertEqual(desired["name"], name)
                self.assertEqual(desired["target"], target)
                self.assertEqual(desired["enforcement"], "active")
                self.assertEqual(desired["conditions"]["ref_name"]["include"], [include])
                self.assertEqual(desired["conditions"]["ref_name"]["exclude"], [])
                self.assertEqual([rule["type"] for rule in desired["rules"]], rule_types)
        by_type = {key: {rule["type"]: rule for rule in module.build_profile_desired(
            key, self.PROFILE_CHECKS[key], "active", approvals=0)["rules"]} for key in ("dev", "main")}
        for key, methods, strict in (("dev", ["squash", "merge"], False), ("main", ["merge"], True)):
            with self.subTest(profile=key):
                params = by_type[key]["pull_request"]["parameters"]
                self.assertEqual(params["allowed_merge_methods"], methods)
                self.assertEqual(params["required_approving_review_count"], 0)
                status = by_type[key]["required_status_checks"]["parameters"]
                self.assertIs(status["strict_required_status_checks_policy"], strict)
                self.assertEqual(status["required_status_checks"],
                                 [{"context": check} for check in sorted(self.PROFILE_CHECKS[key])])
        self.assertEqual(module.build_profile_desired("tags", [], "active")["rules"], [
            {"type": "deletion"},
            {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}},
        ])
        self.assertEqual(module.build_profile_desired("release", [], "active")["rules"],
                         [{"type": "non_fast_forward"}])

    def test_legacy_mode_stays_strict(self) -> None:
        desired = module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None)
        status = next(rule for rule in desired["rules"] if rule["type"] == "required_status_checks")
        self.assertIs(status["parameters"]["strict_required_status_checks_policy"], True)

    def test_profile_strictness_is_compared(self) -> None:
        name = branch_model.PROFILES["dev"].name
        desired = module.build_profile_desired("dev", ["Validate"], "active", approvals=0)
        strict_rules = [
            {**rule, "parameters": {**rule["parameters"], "strict_required_status_checks_policy": True}}
            if rule["type"] == "required_status_checks" else rule
            for rule in desired["rules"]
        ]
        detail = {"id": 7, **desired, "rules": strict_rules}
        client = self._client([{"id": 7, "name": name}], contexts=["Validate"])
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, {"id": 7, **desired}])
        result = module.reconcile(client, "acme/widgets", "", ["Validate"], "abc", "active", False,
                                  profile="dev", approvals=0)
        self.assertEqual(result["action"], "update")
        put = next(call[2] for call in client.calls if call[0] == "PUT")
        status = next(rule for rule in put["rules"] if rule["type"] == "required_status_checks")
        self.assertIs(status["parameters"]["strict_required_status_checks_policy"], False)

    def test_zero_approvals_drop_last_push_approval(self) -> None:
        for approvals, last_push in ((0, False), (1, True)):
            with self.subTest(approvals=approvals):
                desired = module.build_profile_desired("dev", ["Validate"], "active", approvals=approvals)
                params = next(rule for rule in desired["rules"] if rule["type"] == "pull_request")["parameters"]
                self.assertEqual(params["required_approving_review_count"], approvals)
                self.assertIs(params["require_last_push_approval"], last_push)

    def test_main_profile_requires_the_guard_check(self) -> None:
        with self.assertRaisesRegex(module.ReconcileError, "Release guard / verify"):
            module.build_profile_desired("main", ["Validate"], "active")

    def test_release_and_tags_refuse_checks_and_codeql(self) -> None:
        for key in ("release", "tags"):
            with self.subTest(profile=key, refused="check"):
                with self.assertRaises(module.ReconcileError):
                    module.build_profile_desired(key, ["Validate"], "active")
            with self.subTest(profile=key, refused="codeql"):
                with self.assertRaises(module.ReconcileError):
                    module.build_profile_desired(key, [], "active", codeql_threshold="errors")
        for key in ("dev", "main"):
            with self.subTest(profile=key, refused="no check"):
                with self.assertRaises(module.ReconcileError):
                    module.build_profile_desired(key, [], "active")

    def test_profiles_have_no_evaluate_step(self) -> None:
        client = self._client(contexts=["Validate"])
        with self.assertRaisesRegex(module.ReconcileError, r"--dry-run.*--active"):
            module.reconcile(client, "acme/widgets", "", ["Validate"], "abc", "evaluate", False, profile="dev")
        self.assertEqual(client.calls, [])
        result = module.reconcile(client, "acme/widgets", "", ["Validate"], "abc", "evaluate", True, profile="dev")
        self.assertEqual(result["desired"]["enforcement"], "active")
        self.assertEqual(result["profile"], "dev")
        self.assertNotIn("POST", {call[0] for call in client.calls})
        self.assertNotIn("PUT", {call[0] for call in client.calls})

    def test_allow_unpublished_skips_only_named_contexts(self) -> None:
        guard = branch_model.GUARD_CONTEXT
        checks = ["Validate", guard]
        desired = module.build_profile_desired("main", checks, "active", approvals=0)
        client = self._client(contexts=["Validate"])
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **desired}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        result = module.reconcile(client, "acme/widgets", "", checks, "abc", "active", False,
                                  profile="main", approvals=0, allow_unpublished=[guard])
        self.assertEqual(result["action"], "create")
        self.assertTrue(result["matches"])
        with self.assertRaisesRegex(module.ReconcileError, guard):
            module.reconcile(self._client(contexts=["Validate"]), "acme/widgets", "", checks, "abc", "active", False,
                             profile="main", approvals=0)
        strange = self._client(contexts=["Validate"])
        with self.assertRaisesRegex(module.ReconcileError, "Other"):
            module.reconcile(strange, "acme/widgets", "", checks, "abc", "active", False,
                             profile="main", approvals=0, allow_unpublished=["Other"])
        self.assertNotIn("POST", {call[0] for call in strange.calls})

    def test_release_and_tags_need_no_revision(self) -> None:
        desired = module.build_profile_desired("tags", [], "active")
        client = self._client()
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **desired}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired}
        result = module.reconcile(client, "acme/widgets", "", [], None, "active", False, profile="tags")
        self.assertEqual(result["action"], "create")
        self.assertTrue(result["matches"])
        self.assertFalse([call for call in client.calls if "check-runs" in call[1]])

    def test_profile_create_then_noop_repeat(self) -> None:
        name = branch_model.PROFILES["dev"].name
        desired = module.build_profile_desired("dev", ["Validate"], "active", approvals=0)
        summary = {"id": 7, "name": name, "target": "branch", "enforcement": "active"}
        detail = {
            "id": 7, "node_id": "R_7", "name": name, "target": "branch", "enforcement": "active",
            "conditions": desired["conditions"], "rules": desired["rules"],
            "source": "acme/widgets", "source_type": "Repository", "bypass_actors": [],
            "current_user_can_bypass": True, "_links": {"self": {"href": "https://example.test"}},
        }
        client = self._client(contexts=["Validate"])
        client.responses[("POST", "/repos/acme/widgets/rulesets")] = {"id": 7, **detail}
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, detail])
        client.responses[("GET", "/repos/acme/widgets/rulesets?includes_parents=true&per_page=100&page=1")] = deque([[], [summary]])
        first = module.reconcile(client, "acme/widgets", "", ["Validate"], "abc", "active", False, profile="dev", approvals=0)
        second = module.reconcile(client, "acme/widgets", "", ["Validate"], "abc", "active", False, profile="dev", approvals=0)
        self.assertEqual(first["action"], "create")
        self.assertEqual(second["action"], "noop")
        self.assertEqual(len([call for call in client.calls if call[0] == "POST"]), 1)
        self.assertEqual(len([call for call in client.calls if call[0] == "PUT"]), 0)

    def test_legacy_mode_treats_absent_merge_methods_as_github_default(self) -> None:
        name = module.managed_name("acme", "widgets")
        desired = module.build_desired(name, "main", ["gitleaks"], "active", None)
        params = next(rule for rule in desired["rules"] if rule["type"] == "pull_request")["parameters"]
        self.assertNotIn("allowed_merge_methods", params)
        detail_rules = [
            {**rule, "parameters": {**rule["parameters"], "allowed_merge_methods": ["rebase", "merge", "squash"]}}
            if rule["type"] == "pull_request" else rule
            for rule in desired["rules"]
        ]
        client = self._client([{"id": 7, "name": name}])
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = {"id": 7, **desired, "rules": detail_rules}
        result = module.reconcile(client, "acme/widgets", "main", ["gitleaks"], "abc", "active", False)
        self.assertEqual(result["action"], "noop")
        self.assertIsNone(result["profile"])

    def test_policy_view_compares_merge_methods_unordered(self) -> None:
        def view(methods: list[str]) -> dict[str, Any]:
            return module._policy_view(module.build_profile_desired(
                "dev", ["Validate"], "active", merge_methods=methods))

        self.assertEqual(view(["merge", "squash"]), view(["squash", "merge"]))
        self.assertNotEqual(view(["merge"]), view(["merge", "squash"]))

    def test_http_error_carries_status(self) -> None:
        from urllib.error import HTTPError

        error = HTTPError("https://api.github.com", 404, "missing", Message(), io.BytesIO(b"Not Found"))
        with patch.object(module, "urlopen", side_effect=error):
            with self.assertRaises(module.ReconcileError) as caught:
                module.GitHubClient("token").request("GET", "/repos/acme/widgets")
        self.assertEqual(caught.exception.status, 404)

    def _profile_rerun(self, profile: str, checks: list[str], detail_changes: dict[str, Any]) -> tuple[dict[str, Any], FakeClient]:
        """Reconcile ``profile`` once more against an existing ruleset whose readback carries ``detail_changes``."""
        name = branch_model.PROFILES[profile].name
        desired = module.build_profile_desired(profile, checks, "active", approvals=0)
        detail = {"id": 7, "source_type": "Repository", **desired, **detail_changes}
        detail = {key: value for key, value in detail.items() if value is not _ABSENT}
        repaired = {"id": 7, **desired}
        client = self._client([{"id": 7, "name": name}], contexts=checks or None)
        client.responses[("GET", "/repos/acme/widgets/rulesets/7")] = deque([detail, repaired])
        client.responses[("PUT", "/repos/acme/widgets/rulesets/7")] = repaired
        revision = "abc" if checks else None
        result = module.reconcile(client, "acme/widgets", "", checks, revision, "active", False,
                                  profile=profile, approvals=0)
        return result, client

    def test_tags_update_rule_without_parameters_reads_as_false(self) -> None:
        rules = [{"type": "deletion"}, {"type": "update"}]
        result, client = self._profile_rerun("tags", [], {"rules": rules})
        self.assertEqual(result["action"], "noop")
        self.assertNotIn("PUT", {call[0] for call in client.calls})
        rules = [{"type": "deletion"}, {"type": "update", "parameters": None}]
        result, _ = self._profile_rerun("tags", [], {"rules": rules})
        self.assertEqual(result["action"], "noop")

    def test_tags_update_rule_allowing_fetch_and_merge_is_drift(self) -> None:
        rules = [{"type": "deletion"}, {"type": "update", "parameters": {"update_allows_fetch_and_merge": True}}]
        result, client = self._profile_rerun("tags", [], {"rules": rules})
        self.assertEqual(result["action"], "update")
        put = next(call[2] for call in client.calls if call[0] == "PUT")
        self.assertIn({"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}, put["rules"])

    def test_profiles_are_written_without_bypass_actors(self) -> None:
        for key, checks in self.PROFILE_CHECKS.items():
            with self.subTest(profile=key):
                self.assertEqual(module.build_profile_desired(key, checks, "active")["bypass_actors"], [])
        legacy = module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None)
        self.assertNotIn("bypass_actors", legacy)

    def test_profile_bypass_actors_on_readback_are_drift(self) -> None:
        actor = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
        result, client = self._profile_rerun("dev", ["Validate"], {"bypass_actors": [actor]})
        self.assertEqual(result["action"], "update")
        put = next(call[2] for call in client.calls if call[0] == "PUT")
        self.assertEqual(put["bypass_actors"], [])
        for absent in (_ABSENT, []):
            with self.subTest(bypass_actors=absent):
                result, client = self._profile_rerun("dev", ["Validate"], {"bypass_actors": absent})
                self.assertEqual(result["action"], "noop")
                self.assertNotIn("PUT", {call[0] for call in client.calls})

    def test_pull_request_flags_come_from_the_branch_model(self) -> None:
        for approvals in (0, 1, 2):
            with self.subTest(approvals=approvals):
                desired = module.build_profile_desired("dev", ["Validate"], "active", approvals=approvals)
                params = next(rule for rule in desired["rules"] if rule["type"] == "pull_request")["parameters"]
                expected = branch_model.pull_request_flags(approvals)
                self.assertEqual({key: params[key] for key in expected}, expected)
                self.assertEqual(set(params), {"required_approving_review_count", "allowed_merge_methods", *expected})
        self.assertEqual(branch_model.pull_request_flags(0), {
            "dismiss_stale_reviews_on_push": True, "require_code_owner_review": False,
            "require_last_push_approval": False, "required_review_thread_resolution": False})
        self.assertIs(branch_model.pull_request_flags(1)["require_last_push_approval"], True)
        legacy = module.build_desired(module.managed_name("acme", "widgets"), "main", ["gitleaks"], "active", None)
        self.assertEqual(json.dumps(legacy), json.dumps({
            "name": "ci-kit/security/acme/widgets", "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
            "rules": [
                {"type": "deletion"}, {"type": "non_fast_forward"},
                {"type": "pull_request", "parameters": {
                    "required_approving_review_count": 1, "dismiss_stale_reviews_on_push": True,
                    "require_code_owner_review": False, "require_last_push_approval": True,
                    "required_review_thread_resolution": False}},
                {"type": "required_status_checks", "parameters": {
                    "required_status_checks": [{"context": "gitleaks"}],
                    "strict_required_status_checks_policy": True}},
            ],
        }))

    def test_client_repr_hides_the_token(self) -> None:
        self.assertNotIn("s3cr3t-token", repr(module.GitHubClient("s3cr3t-token")))

    def test_cli_profile_flags(self) -> None:
        args = module.parser().parse_args([
            "--repo", "acme/widgets", "--profile", "main", "--check", "Validate",
            "--allowed-merge-method", "merge", "--allowed-merge-method", "squash",
            "--approvals", "0", "--allow-unpublished", "A", "--allow-unpublished", "B",
        ])
        self.assertEqual(args.profile, "main")
        self.assertEqual(args.merge_methods, ["merge", "squash"])
        self.assertEqual(args.approvals, 0)
        self.assertEqual(args.allow_unpublished, ["A", "B"])
        for bad in (["--profile", "other"], ["--allowed-merge-method", "fast-forward"]):
            with self.subTest(argv=bad), patch("sys.stderr", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as caught:
                    module.parser().parse_args(["--repo", "acme/widgets", *bad])
                self.assertEqual(caught.exception.code, 2)
        for argv in (
            ["--profile", "dev", "--branch", "main", "--check", "Validate", "--dry-run"],
            ["--profile", "dev", "--check", "Validate"],
            ["--approvals", "-1", "--check", "gitleaks"],
        ):
            with self.subTest(argv=argv), patch("sys.stderr", new_callable=io.StringIO), \
                    patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(SystemExit) as caught:
                    module.main(["--repo", "acme/widgets", *argv])
                self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    main()
