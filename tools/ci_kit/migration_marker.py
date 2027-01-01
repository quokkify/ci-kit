"""Required check contexts that the pilot CI gate expects."""
from __future__ import annotations

CHECKS_AFTER = {"core": ["ci / gate"]}
# The aggregate (`complete`) jobs: Gitleaks adds its own context, CodeQL reports the CodeQL context code scanning already requires.
GITLEAKS_AGGREGATE_CHECK = "Gitleaks"


def security_contexts(answers: dict) -> list[str]:
    """Required contexts of the codeql/gitleaks workflows, from security module answers."""
    contexts = []
    if answers.get("codeql") is True:
        contexts.append("CodeQL")
    if answers.get("gitleaks") is True:
        name = answers.get("gitleaks_job_name")
        contexts.append(name if isinstance(name, str) and name.strip() else "gitleaks")
        if answers.get("gitleaks_aggregate") is True and GITLEAKS_AGGREGATE_CHECK not in contexts:
            contexts.append(GITLEAKS_AGGREGATE_CHECK)
    return contexts
