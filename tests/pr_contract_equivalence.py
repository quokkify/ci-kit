"""Replay the pre-generation workflow and the in-memory rendering in isolation.

Run with python tests/pr_contract_equivalence.py [--base origin/dev]. The default
revision keeps the comparison reproducible after merging the generated workflow.
"""

import argparse
import json
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from test_pr_contract import PrContractTests, event

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from render_pr_contract import render

BASE = "3cd788b98e8c4ebd5ed7f93806aad6ee699c264c"
SEED = 20261217
COUNT = 1024


def fixtures():
    for payload, _ in PrContractTests.contract_cases().values():
        yield payload
    yield from PrContractTests.bot_cases()
    yield event("feat: missing scope", branch="renovate/x")
    for branch in ("renovate/x", "release-please--branches--main", "ci-kit/update", "automation/y"):
        yield event("feat: add x", branch=branch)
    yield event("feat(api)!: drop v1")
    yield event("feat(core): add x")
    yield event("chore(core): check streams")
    yield event("private %0A::error::")
    for body in PrContractTests.section_cases():
        yield event("feat(core)!: publish changes", body)


def generated():
    rng = random.Random(SEED)
    titles = (
        "feat(api)!: remove v1", "feat(core): café 🚀", "fix(工具): " + "長" * 100,
        "bad %0A::warning::x\r\n::error::y", "perf(core): speed up parse_args()",
        "fix: missing scope", "refactor(api): change file.py", "docs(i18n): naïve пример",
    )
    fragments = (
        "## Release note\nПривет 🌍", "## Release note\n<!-- hidden -->",
        "## Migration\n1. Update.", "## Highlight\n<details><summary>More</summary></details>",
        "## Usage example\n```md\n## Release note\nignored\n```",
        "~~~\n## Migration\n~~~", "## Release note\nA\n## Release note\nB",
        "## Breaking changes\n<!-- unfinished", "## Release notes\n" + "é" * 301,
        "## Release note\n### Heading\n%\r\n::warning::", "## Usage example\n---",
    )
    for number in range(COUNT):
        sep = rng.choice(("\n", "\r\n", "\r"))
        body = "\n".join(rng.choices(fragments, k=rng.randrange(5))).replace("\n", sep)
        label = rng.choice(("", "", "release-notes: title-only", "release-notes: internal", "release-notes: other"))
        login, kind = rng.choice((("human", "User"),) * 6 + (("app[bot]", "User"), ("app%\r\n::error::", "Bot")))
        yield event(f"{rng.choice(titles)} #{number}", body, labels=(label,) if label else (),
                    login=login, user_type=kind)


def run(script, payload, enforce):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path, output, summary = (root / name for name in ("event.json", "output", "summary"))
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        env = {"GITHUB_EVENT_PATH": str(path), "GITHUB_OUTPUT": str(output),
               "GITHUB_STEP_SUMMARY": str(summary), "ENFORCE": str(enforce).lower()}
        result = subprocess.run([sys.executable, "-I", "-c", script], cwd=root, env=env,
                                capture_output=True, timeout=10)
        return {
            "exit": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            "GITHUB_OUTPUT": output.read_bytes() if output.exists() else None,
            "GITHUB_STEP_SUMMARY": summary.read_bytes() if summary.exists() else None,
        }


def compare(old, new, case):
    index, payload, enforce = case
    before, after = (run(script, payload, enforce) for script in (old, new))
    differences = [key for key in before if before[key] != after[key]]
    if before["exit"] not in (0, 1) or before["stderr"] or not before["GITHUB_STEP_SUMMARY"]:
        differences.append("invalid reference")
    if differences:
        # Never echo annotations, summaries or PR content as workflow commands.
        return f"case {index}, enforce={enforce}, fields={','.join(differences)}"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=BASE)
    args = parser.parse_args()
    reference = subprocess.check_output(
        ["git", "show", f"{args.base}:.github/workflows/pr-contract.yml"], cwd=ROOT,
    )
    old, new = (yaml.safe_load(data)["jobs"]["contract"]["steps"][0]["run"] for data in (reference, render()))
    saved = list(fixtures())
    cases = [(i, payload, enforce) for i, payload in enumerate([*saved, *generated()], 1)
             for enforce in (False, True)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        failures = [item for item in pool.map(lambda case: compare(old, new, case), cases) if item]
    print(f"seed={SEED} fixtures={len(saved)} generated={COUNT} comparisons={len(cases)} differences={len(failures)}")
    for item in failures[:10]:
        print(item)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
