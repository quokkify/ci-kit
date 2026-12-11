"""Branch model of the release flow: ``dev`` -> ``release/X.Y.Z`` -> ``main``.

Frozen data, and no I/O: the branch names, the guard check, the paths that show
the flow is installed, the review flags of a pull_request rule, the four
repository rulesets and the repository merge settings the flow relies on.
"""
from __future__ import annotations

from dataclasses import dataclass

DEV = "dev"
MAIN = "main"
RELEASE_PREFIX = "release/"
BACK_MERGE_PREFIX = "back-merge/"
GUARD_CONTEXT = "Release guard / verify"
FLOW_RULESET_PREFIX = "ci-kit/flow/"
# The release module's Copier answers, and the engine's declaration it renders.
RELEASE_ANSWERS = ".copier-answers.release.yml"
DECLARATION = ".ci/modules/release.yml"
RELEASE_PLEASE_DIR = ".github/release-please"
FLEET_APPROVALS = 0
# GitHub's default when a ruleset's pull_request rule omits allowed_merge_methods.
MERGE_METHODS = ("merge", "squash", "rebase")


def pull_request_flags(approvals: int) -> dict[str, bool]:
    """The review flags the reconciler writes in a pull_request rule with ``approvals`` required reviews.

    With zero approvals a last-push approval would still demand a second person,
    so it is on only when approvals > 0.
    """
    return {
        "dismiss_stale_reviews_on_push": True,
        "require_code_owner_review": False,
        "require_last_push_approval": approvals > 0,
        "required_review_thread_resolution": False,
    }


@dataclass(frozen=True)
class RulesetProfile:
    key: str
    name: str
    target: str
    include: str
    rules: tuple[str, ...]
    merge_methods: tuple[str, ...] | None
    takes_checks: bool
    strict_checks: bool


_PROTECTED_BRANCH_RULES = ("deletion", "non_fast_forward", "pull_request", "required_status_checks")

PROFILES: dict[str, RulesetProfile] = {
    "dev": RulesetProfile(
        key="dev", name=f"{FLOW_RULESET_PREFIX}dev", target="branch", include=f"refs/heads/{DEV}",
        rules=_PROTECTED_BRANCH_RULES, merge_methods=("squash", "merge"),
        takes_checks=True, strict_checks=False,
    ),
    "main": RulesetProfile(
        key="main", name=f"{FLOW_RULESET_PREFIX}main", target="branch", include=f"refs/heads/{MAIN}",
        rules=_PROTECTED_BRANCH_RULES, merge_methods=("merge",),
        takes_checks=True, strict_checks=True,
    ),
    "release": RulesetProfile(
        key="release", name=f"{FLOW_RULESET_PREFIX}release", target="branch", include=f"refs/heads/{RELEASE_PREFIX}**",
        rules=("non_fast_forward",), merge_methods=None,
        takes_checks=False, strict_checks=False,
    ),
    "tags": RulesetProfile(
        key="tags", name=f"{FLOW_RULESET_PREFIX}tags", target="tag", include="refs/tags/v*",
        rules=("deletion", "update"), merge_methods=None,
        takes_checks=False, strict_checks=False,
    ),
}

REPOSITORY_SETTINGS: dict[str, bool | str] = {
    "allow_merge_commit": True,
    "allow_squash_merge": True,
    "allow_rebase_merge": False,
    "allow_auto_merge": True,
    "delete_branch_on_merge": True,
    "merge_commit_title": "PR_TITLE",
    "squash_merge_commit_title": "PR_TITLE",
}
