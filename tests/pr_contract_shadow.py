"""Replay the reference fixtures and optional toolkit PR against the installed CLI."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from test_pr_contract import PrContractTests, event


def expected(code, output):
    findings = []
    for line in output.splitlines():
        if line.startswith("::notice title=PR contract::Skipped: bot pull request ("):
            return {"verdict": "skip", "skipped": "bot", "findings": []}
        header = line.split("::", 2)[1]
        level, title = header.split(" title=", 1)
        findings.append({"severity": level, "title": title})
    return {"verdict": "fail" if code else "pass", "skipped": None, "findings": findings}


def compare(reference, payload, case, enforce):
    mode = "enforce" if enforce else "warn"
    try:
        code, stdout, stderr, _ = reference.run_check_streams(payload, enforce=enforce)
        if stderr or code not in (0, 1):
            raise ValueError
        wanted = expected(code, stdout)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            command = ["ci-kit", "pr-contract", "--event", str(path), "--format", "json"]
            if enforce:
                command.append("--enforce")
            result = subprocess.run(
                command, cwd=directory, env={"PATH": os.environ["PATH"]}, capture_output=True, timeout=5,
            )
        status = result.returncode
        if not result.stderr and status == code and json.loads(result.stdout) == wanted:
            return True
    except subprocess.TimeoutExpired:
        status = 124
    except FileNotFoundError:
        status = 127
    except (OSError, ValueError, IndexError, RecursionError):
        status = 2
    print(f"::warning title=PR contract shadow::{case} {mode} comparison failed (exit code {status}).")
    return False


def main():
    PrContractTests.setUpClass()
    reference = PrContractTests()
    fixtures = [payload for payload, _ in reference.contract_cases().values()]
    fixtures.extend(reference.bot_cases())
    fixtures.append(event("feat: missing scope", branch="renovate/x"))
    cases = [(f"fixture-{i}", payload) for i, payload in enumerate(fixtures, 1)]
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        cases.append(("toolkit-pr", json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())))
    for case, payload in cases:
        for enforce in (False, True):
            if not compare(reference, payload, case, enforce):
                return
    print(f"PR contract shadow matched {len(fixtures)} fixtures in both modes.")
    if len(cases) > len(fixtures):
        print("PR contract shadow matched the toolkit PR in both modes.")


if __name__ == "__main__":
    main()
