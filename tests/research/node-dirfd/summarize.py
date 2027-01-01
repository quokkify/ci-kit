"""Judge driver results against criteria.md and print a Markdown report.

Usage: python3 -I summarize.py <results.jsonl>

Exit 1 when a candidate or the Python collector reads a decoy, or a cell crashed. An invalid harness
(no positive control leaked, or a candidate never aborted) only emits warnings. The report is also
appended to $GITHUB_STEP_SUMMARY when that variable is set.
"""

import json
import os
import sys
from collections import Counter

CANDIDATES = ("chdir", "proc")
STRESS_CONTROLS = {"A1": ("naive", "chdir-noverify", "path-check"), "A2": ("chdir-noverify",), "A3": ("chdir-follow",)}
INJECT_CONTROLS = ("chdir-noverify", "chdir-follow", "naive", "path-check")


def outcome(result: str) -> str:
    return result.split("(", 1)[0]


def evaluate(records: list) -> tuple:
    errors, warnings, lines = [], [], []
    runner = records[0].get("runner", "?") if records else "?"
    runtimes = sorted({r["runtime"] for r in records if "runtime" in r})
    lines += [f"## Node directory-walk probe · {runner}", "", f"Runtimes: {', '.join(runtimes)}", ""]

    for record in (r for r in records if r["kind"] == "error"):
        errors.append(f"{record['cell']} crashed: {record['detail'].strip()[-300:]}")

    primitives = [r for r in records if r["kind"] == "primitive"]
    lines += ["| Primitive | Expected | Got |", "| --- | --- | --- |"]
    for record in primitives:
        lines.append(f"| {record['id']} {record['desc']} | {record['expected']} | {record['got']} |")
        if not record["ok"]:
            warnings.append(f"primitive {record['id']} returned {record['got']}, expected {record['expected']}")

    inject = [r for r in records if r["kind"] == "inject"]
    tally: dict = {}
    for record in inject:
        tally.setdefault(record["mode"], Counter())[outcome(record["result"])] += 1
        if record["mode"] in CANDIDATES and outcome(record["result"]) == "DECOY":
            errors.append(f"candidate {record['mode']} read the decoy: {record['attack']} at {record['point']}")
    lines += ["", "| Injected walker | DECOY | ABORT | CLEAN |", "| --- | --- | --- | --- |"]
    for mode, counts in tally.items():
        lines.append(f"| {mode} | {counts['DECOY']} | {counts['ABORT']} | {counts['CLEAN']} |")
    for mode in INJECT_CONTROLS:
        if mode in tally and tally[mode]["DECOY"] == 0:
            warnings.append(f"harness: injected control {mode} never read the decoy")

    stress = [r for r in records if r["kind"] == "stress"]
    lines += ["", "| Attack | Walker | N | DECOY | ABORT | CLEAN | ms | Swaps |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in stress:
        lines.append(
            f"| {r['attack']} | {r['walker']} | {r['n']} | {r['decoy']} | {r['abort']} | {r['clean']} "
            f"| {r['ms']} | {r['swapper']['swaps']} {r['swapper']['style']} |"
        )
        if r["walker"] in CANDIDATES and r["decoy"]:
            errors.append(f"candidate {r['walker']} read the decoy {r['decoy']} times under {r['attack']}")
        if r["walker"] == "python" and r["decoy"]:
            errors.append(f"the Python collector read the decoy {r['decoy']} times under {r['attack']}")
        if r["walker"] in CANDIDATES and not r["abort"]:
            warnings.append(f"harness: {r['walker']} never aborted under {r['attack']}, so the swaps may have missed it")
        if not r["swapper"]["restored"]:
            warnings.append(f"harness: the {r['attack']} swapper did not restore the tree")
    for attack, controls in STRESS_CONTROLS.items():
        cells = [r for r in stress if r["attack"] == attack]
        if cells and not any(r["decoy"] for r in cells if r["walker"] in controls):
            warnings.append(f"harness: no positive control read the decoy under {attack}")

    verdict = "FAIL" if errors else ("PASS with harness warnings" if warnings else "PASS")
    lines += ["", f"**Verdict: {verdict}**", ""]
    lines += [f"- Error: {e}" for e in errors] + [f"- Warning: {w}" for w in warnings]
    return errors, warnings, "\n".join(lines) + "\n"


def main() -> None:
    with open(sys.argv[1]) as handle:
        records = [json.loads(line) for line in handle if line.strip()]
    errors, warnings, report = evaluate(records)
    print(report)
    for message in errors:
        print(f"::error::{message}")
    for message in warnings:
        print(f"::warning::{message}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as handle:
            handle.write(report)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
