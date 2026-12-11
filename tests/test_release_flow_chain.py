"""Whole releases through the commands in sequence, on one origin: the seams between cut, refresh, guard, tag and
back-merge that the per-command suites start past."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import test_release_flow_cut_refresh as base
from ci_kit.release.back_merge import back_merge
from ci_kit.release.flow import guard, tag
from ci_kit.release.prepare import CHANGELOG, load_renderer
from module_test_support import git
from test_release_flow_back_merge import MERGED, FakeClock
from test_release_flow_guard_tag import GuardTagFixture

OLD_CHANGELOG = base.OLD_CHANGELOG
versions = base.versions


class ReleaseChainFixture(GuardTagFixture):
    def setUp(self):
        super().setUp()
        self.clock = FakeClock()

    def ok(self, code: int) -> None:
        self.assertEqual(code, 0, self.stderr)

    def guard_head(self, branch: str) -> int:
        return self.call(guard, self.run_at(branch), head_ref=branch, head_repository="acme/widget")

    def tag_main(self) -> dict[str, str]:
        self.ok(self.call(tag, self.run_at("main"), sha=self.origin.rev("refs/heads/main")))
        return self.outputs()

    def back_merge_release(self, released: dict[str, str]) -> None:
        """Back-merge through the fake: the new pull request reports mergeable, then merges with a merge commit."""
        number = max(self.gh.prs) + 1
        self.gh.pr_script[number] = [{"mergeable": True, "mergeable_state": "blocked"}, MERGED]
        self.ok(self.call(back_merge, self.run_at("main"), tag=released["tag"], sha=released["sha"],
                          clock=self.clock, sleep=self.clock.sleep))
        self.assertEqual(self.gh.prs[number]["title"], f"Back-merge release {released['version']}")
        self.assertTrue(self.gh.prs[number]["merged"])
        git(self.origin.path, "merge-base", "--is-ancestor", released["sha"], "refs/heads/dev")

    def release_pull(self, version: str) -> int:
        (number,) = [number for number, pull in self.gh.prs.items() if pull["title"] == f"Release {version}"]
        return number

    def top_section(self, rev: str) -> str:
        return load_renderer().top_section(self.origin.show(rev, CHANGELOG))[2]


class ReleaseChainTests(ReleaseChainFixture):
    def test_a_release_and_the_next_one_through_every_command(self):
        self.ok(self.cut())
        picked = self.add_commit("fix(api): trim input", 15)
        self.origin.cherry_pick(picked, branch="release/1.3.0")
        self.ok(self.refresh("release/1.3.0"))
        self.assertIn("trim input", self.top_section("refs/heads/release/1.3.0"))
        self.ok(self.guard_head("release/1.3.0"))

        reviewed = self.origin.rev("refs/heads/release/1.3.0")
        merge = self.gh.merge(self.release_pull("1.3.0"))
        self.assertEqual(self.origin.rev(f"{merge}^2"), reviewed)
        released = self.tag_main()
        self.assertEqual(released, {"released": "true", "version": "1.3.0", "tag": "v1.3.0", "sha": merge})
        self.assertEqual(self.origin.rev("refs/tags/v1.3.0"), merge)
        notes = self.gh.releases["v1.3.0"]["body"]
        for entry in ("add search", "handle empty query", "trim input"):
            self.assertIn(entry, notes)

        self.back_merge_release(released)

        self.stderr = ""
        self.assertEqual(self.cut(), 3, "the fix picked into 1.3.0 is not released again")
        self.assertIn("nothing to release since v1.3.0", self.stderr)

        self.add_commit("fix(api): keep order", 19)
        self.stderr = ""
        self.assertEqual(self.cut(), 1)
        self.assertIn("CIK-REL-002 finish or cancel the open release first: release/1.3.0 (released as v1.3.0: "
                      "delete the branch)", self.stderr)
        git(self.origin.path, "update-ref", "-d", "refs/heads/release/1.3.0")
        self.stderr = ""
        self.ok(self.cut())
        self.assertEqual(self.outputs()["version"], "1.3.1")
        top = self.top_section("refs/heads/release/1.3.1")
        self.assertIn("keep order", top)
        self.assertNotIn("trim input", top)
        self.assertIn("## [1.3.1](https://github.com/acme/widget/compare/v1.3.0...v1.3.1)", top)
        body = self.gh.prs[self.release_pull("1.3.1")]["body"]
        self.assertIn("keep order", body)
        self.assertNotIn("trim input", body)

    def test_a_hotfix_released_while_a_release_is_open(self):
        self.ok(self.cut())
        self.origin.branch("release/1.2.1", "refs/heads/main")
        self.add_commit("fix(api): crash", 16, branch="release/1.2.1")
        self.ok(self.refresh("release/1.2.1"))
        self.ok(self.guard_head("release/1.2.1"))

        hotfix = self.gh.merge(self.release_pull("1.2.1"))
        released = self.tag_main()
        self.assertEqual(released, {"released": "true", "version": "1.2.1", "tag": "v1.2.1", "sha": hotfix})
        self.assertIn("crash", self.gh.releases["v1.2.1"]["body"])
        self.back_merge_release(released)

        self.stderr = ""
        self.assertEqual(self.guard_head("release/1.3.0"), 1)
        self.assertIn("CIK-REL-007 release/1.3.0 does not contain main", self.stderr)
        renderer = load_renderer()
        hotfix_section = renderer.top_section(self.origin.show("refs/heads/main", CHANGELOG))[2].strip()
        open_section = self.top_section("refs/heads/release/1.3.0").strip()
        resolved = f"# Changelog\n\n{hotfix_section}\n\n{open_section}\n\n" + OLD_CHANGELOG[len("# Changelog\n\n"):]
        self.origin.merge("main", "release/1.3.0", "Merge main into release/1.3.0",
                          resolve={CHANGELOG: resolved, "version.txt": "1.3.0\n"})
        self.ok(self.refresh("release/1.3.0"))
        text = self.origin.show("refs/heads/release/1.3.0", CHANGELOG)
        self.assertEqual(versions(text), ["1.3.0", "1.2.1", "1.2.0"])
        self.assertIn("## [1.3.0](https://github.com/acme/widget/compare/v1.2.1...v1.3.0)", text)
        self.assertNotIn("crash", self.top_section("refs/heads/release/1.3.0"))
        self.ok(self.guard_head("release/1.3.0"))

        merge = self.gh.merge(self.release_pull("1.3.0"))
        released = self.tag_main()
        self.assertEqual(released, {"released": "true", "version": "1.3.0", "tag": "v1.3.0", "sha": merge})
        self.assertNotIn("crash", self.gh.releases["v1.3.0"]["body"])
        self.assertIn("add search", self.gh.releases["v1.3.0"]["body"])
        self.back_merge_release(released)


if __name__ == "__main__":
    unittest.main()
