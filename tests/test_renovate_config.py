from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENOVATE_PATH = ROOT / "renovate/default.json"
CHECKED_IN_RENOVATE_PATH = ROOT / ".github/renovate.json"
TEMPLATE_RENOVATE_PATH = ROOT / "modules/renovate/template/.github/renovate.json.jinja"


class RenovateConfigTests(unittest.TestCase):
    def test_toolkit_docs_updater_is_excluded_from_release(self) -> None:
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(
            config["semanticCommitType"],
            "{{#if (equals depName 'quokkify/ci-kit')}}docs{{else}}deps{{/if}}",
        )
        self.assertNotIn("semanticCommitScope", config)
        template = TEMPLATE_RENOVATE_PATH.read_text(encoding="utf-8")
        self.assertIn('"semanticCommitType": "deps"', template)
        self.assertNotIn("semanticCommitScope", template)

    def test_dependency_titles_are_deps_in_local_and_generated_configs(self) -> None:
        config = json.loads(RENOVATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(config["semanticCommits"], "enabled")
        self.assertEqual(config["semanticCommitType"], "deps")
        self.assertEqual(config["semanticCommitScope"], "{{manager}}")

        toolkit_config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(toolkit_config["semanticCommits"], "enabled")
        self.assertIn("{{else}}deps{{/if}}", toolkit_config["semanticCommitType"])
        self.assertNotIn("semanticCommitScope", toolkit_config)

        template = TEMPLATE_RENOVATE_PATH.read_text(encoding="utf-8")
        self.assertIn('"semanticCommits": "enabled"', template)
        self.assertIn('"semanticCommitType": "deps"', template)
        self.assertNotIn("semanticCommitScope", template)
        self.assertNotIn('"semanticCommitType": "chore"', template)

    def test_quokkify_library_updates_are_created_and_merged_immediately(self) -> None:
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        rules = config["packageRules"]
        index = next(i for i, rule in enumerate(rules) if rule.get("matchPackageNames") == ["/^quokkify\\//"])
        rule = rules[index]
        self.assertNotIn("major", rule["matchUpdateTypes"])
        self.assertEqual(
            sorted(rule["matchUpdateTypes"]), ["digest", "minor", "patch", "pin", "pinDigest"]
        )
        self.assertIsNone(rule["minimumReleaseAge"])
        self.assertFalse(rule["dependencyDashboardApproval"])
        self.assertEqual(rule["prCreation"], "immediate")
        self.assertTrue(rule["automerge"])
        ci_kit = next(i for i, r in enumerate(rules) if r.get("matchPackageNames") == ["/^quokkify\\/ci-kit$/"])
        self.assertLess(index, ci_kit, "the ci-kit docs rule must come later so it keeps the docs type")
        presets = [entry for entry in config["extends"] if "renovate-presets" in entry]
        self.assertTrue(presets)
        for entry in presets:
            self.assertRegex(entry, r"#v\d+\.\d+\.\d+$", "a shared preset must be pinned to a release tag")

    def test_ci_kit_documentation_updates_are_docs_and_automerge_immediately(self) -> None:
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        rule = next(
            rule for rule in config["packageRules"]
            if rule.get("matchPackageNames") == ["/^quokkify\\/ci-kit$/"]
        )
        self.assertEqual(rule["semanticCommitType"], "docs")
        self.assertIsNone(rule["semanticCommitScope"])
        self.assertIsNone(rule["minimumReleaseAge"])
        self.assertFalse(rule["dependencyDashboardApproval"])
        self.assertEqual(rule["prCreation"], "immediate")
        self.assertTrue(rule["automerge"])

    def test_pages_publisher_pin_is_managed_but_never_automerged(self) -> None:
        # Regression guard: the privileged Pages job installs tools/allure-gh-pages from its lock.
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        self.assertIn("npm", config["enabledManagers"])
        # Renovate merges managerFilePatterns with the manager default, so a custom npm pattern would not scope anything.
        self.assertNotIn("npm", config)
        rule = next(rule for rule in config["packageRules"] if rule.get("matchFileNames") == ["tools/allure-gh-pages/**"])
        self.assertEqual(rule["matchManagers"], ["npm"])
        self.assertIs(rule["automerge"], False)
        self.assertEqual(rule["minimumReleaseAge"], "7 days")

    def test_npm_updates_wait_for_a_person(self) -> None:
        # The CLI checks are path-filtered, so they cannot be required and automerge would not wait for them.
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        npm = [rule for rule in config["packageRules"] if rule.get("matchManagers") == ["npm"]]
        self.assertIn({"matchManagers": ["npm"], "automerge": False},
                      [{key: value for key, value in rule.items() if key != "description"} for rule in npm])
        self.assertTrue(all(rule["automerge"] is False for rule in npm))

    def test_renovate_validator_updates_after_one_day(self) -> None:
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        rule = next(
            rule for rule in config["packageRules"]
            if rule.get("matchPackageNames") == ["renovate"]
        )
        self.assertEqual(rule["matchDatasources"], ["npm"])
        self.assertEqual(rule["minimumReleaseAge"], "1 day")

    def test_allure_action_updates_share_one_cross_manager_group(self) -> None:
        config = json.loads(RENOVATE_PATH.read_text(encoding="utf-8"))
        rules = [
            rule
            for rule in config["packageRules"]
            if rule.get("matchPackageNames") == ["quokkify/allure-report-action"]
        ]

        self.assertEqual(len(rules), 1)
        self.assertEqual(
            rules[0],
            {
                "description": "Deduplicate Allure action updates across built-in and custom managers.",
                "matchManagers": ["github-actions", "custom.regex"],
                "matchPackageNames": ["quokkify/allure-report-action"],
                "matchUpdateTypes": ["minor", "patch", "digest"],
                "groupName": "quokkify/allure-report-action non-major updates",
            },
        )

    def test_allure_action_update_is_not_hidden_by_a_broad_ignore(self) -> None:
        config = json.loads(RENOVATE_PATH.read_text(encoding="utf-8"))
        self.assertIn("github-actions", config["enabledManagers"])
        self.assertIn("custom.regex", config["enabledManagers"])
        self.assertFalse(any("allure-report-action" in rule.get("matchPackageNames", []) and rule.get("enabled") is False for rule in config["packageRules"]))

    def test_python_pip_and_runtime_custom_managers_are_present(self) -> None:
        for path in (CHECKED_IN_RENOVATE_PATH,):
            config = json.loads(path.read_text(encoding="utf-8"))
            managers = config["customManagers"]
            pip = next(item for item in managers if item.get("depNameTemplate") == "pip")
            runtime = next(item for item in managers if item.get("depNameTemplate") == "python")
            self.assertEqual(pip["datasourceTemplate"], "pypi")
            self.assertEqual(pip["versioningTemplate"], "pep440")
            self.assertEqual(runtime["datasourceTemplate"], "python-version")
            self.assertEqual(runtime["versioningTemplate"], "python")
        template = TEMPLATE_RENOVATE_PATH.read_text(encoding="utf-8")
        self.assertIn('"depNameTemplate": "pip"', template)
        self.assertIn('"depNameTemplate": "python"', template)
        self.assertIn('"datasourceTemplate": "python-version"', template)
        self.assertIn('"versioningTemplate": "python"', template)

    def test_pip_managers_still_match_after_a_two_part_release(self) -> None:
        # Regression guard: pip 26.3 has no patch segment; Renovate re-extracts after autoreplace and
        # aborted the update when the pattern demanded X.Y.Z.
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        pip = next(item for item in config["customManagers"] if item.get("depNameTemplate") == "pip")
        patterns = [re.compile(pattern.replace("(?<", "(?P<")) for pattern in pip["matchStrings"]]
        snippets = (
            '  pip-version:\n    description: Pip version.\n    required: false\n    default: "{}"\n',
            '    "pip-version": {{\n      "default": "{}",\n',
        )
        for version in ("26.2.2", "26.3"):
            for snippet in snippets:
                text = snippet.format(version)
                matches = [m["currentValue"] for p in patterns if (m := p.search(text))]
                self.assertEqual(matches, [version], text)
        template = TEMPLATE_RENOVATE_PATH.read_text(encoding="utf-8")
        self.assertIn('pip-version:\\\\s*\\\\\\"(?<currentValue>\\\\d+\\\\.\\\\d+(?:\\\\.\\\\d+)?)', template)

    def test_own_workflows_named_like_template_workflows_stay_updatable(self) -> None:
        sources = list(ROOT.glob("modules/*/template/.github/workflows"))
        template_names = {path.name.removesuffix(".jinja") for source in sources for path in source.iterdir()}
        own = sorted(f".github/workflows/{path.name}" for path in (ROOT / ".github/workflows").iterdir() if path.name in template_names)
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        rule = config["packageRules"][-1]
        self.assertIs(rule.get("enabled"), True)
        self.assertEqual(sorted(rule["matchFileNames"]), own)
        self.assertNotIn("matchManagers", rule)

    def test_pages_publisher_node_range_is_not_updated_by_renovate(self) -> None:
        # Regression guard: the github-actions manager reads node-version of actions/setup-node as
        # depName "node" (packageName actions/node-versions, github-releases); the validator pins this one file's range literally.
        config = json.loads(CHECKED_IN_RENOVATE_PATH.read_text(encoding="utf-8"))
        matching = [
            rule for rule in config["packageRules"]
            if rule.get("matchFileNames") == [".github/workflows/allure-pages.yml"]
        ]
        self.assertEqual(len(matching), 1)
        rule = matching[0]
        self.assertIs(rule.get("enabled"), False)
        self.assertEqual(rule["matchManagers"], ["github-actions"])
        self.assertEqual(rule["matchDepNames"], ["node"])
        self.assertEqual(rule["matchDatasources"], ["github-releases"])
        self.assertEqual(rule["matchPackageNames"], ["actions/node-versions"])
        # Renovate extracts setup-node's node-version as depName node (actions/node-versions); the rule
        # must stay constrained by depName so it never disables the actions/setup-node action itself.
        self.assertNotIn("actions/setup-node", rule["matchDepNames"] + rule["matchPackageNames"])
        self.assertNotIn("matchUpdateTypes", rule)
        self.assertIn("engines", rule["description"])
        # The workflow keeps the range the rule protects, so the rule cannot silently go stale.
        workflow = (ROOT / ".github/workflows/allure-pages.yml").read_text(encoding="utf-8")
        self.assertIn('node-version: ">=22.18 <23"', workflow)


if __name__ == "__main__":
    unittest.main()
