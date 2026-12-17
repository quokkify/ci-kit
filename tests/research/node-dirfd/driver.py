"""Run the deterministic checks and every stress cell, one JSON record per output line.

Usage: python3 -I driver.py --base DIR --collector PATH --out FILE [--node PATH] [--n N]

--base must be an empty or disposable directory outside the checkout. --collector is the shipped
Python collector, actions/junit-step-summary/junit_step_summary.py.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_N = 10000  # Keep in step with criteria.md.
CELL_TIMEOUT_SECONDS = 600


def stress_cells(system: str) -> dict:
    """Walkers per attack: candidates, the Python control and the controls expected to leak."""
    proc = ["proc"] if system == "linux" else []
    return {
        "A1": ["chdir", *proc, "python", "naive", "chdir-noverify", "path-check"],
        "A2": ["chdir", *proc, "python", "chdir-noverify"],
        "A3": ["chdir", *proc, "python", "chdir-follow"],
    }


def run_inject(node: str, base: str, env: dict) -> list:
    inject_base = os.path.join(base, "inject")
    os.makedirs(inject_base)
    result = subprocess.run(
        [node, "--no-warnings", os.path.join(HERE, "inject.mjs"), inject_base],
        capture_output=True, text=True, timeout=CELL_TIMEOUT_SECONDS, cwd=base, check=False,
    )
    records = [{**env, **json.loads(line)} for line in result.stdout.splitlines() if line.strip()]
    if result.returncode != 0:
        records.append({**env, "kind": "error", "cell": "inject", "detail": result.stderr[-2000:]})
    return records


def run_cell(node: str, collector: str, base: str, attack: str, walker: str, n: int, env: dict) -> dict:
    stress_base = os.path.join(base, "stress")
    os.makedirs(stress_base, exist_ok=True)
    subprocess.run([node, os.path.join(HERE, "fixture.mjs"), stress_base], check=True, cwd=base)
    root = os.path.join(stress_base, "root")
    stop = os.path.join(stress_base, "STOP")
    if os.path.exists(stop):
        os.unlink(stop)
    swapper = subprocess.Popen(
        [sys.executable, "-I", os.path.join(HERE, "swapper.py"), attack, stress_base, stop],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=base,
    )
    if walker == "python":
        command = [sys.executable, "-I", os.path.join(HERE, "collector_control.py"), collector, root, str(n)]
    else:
        command = [node, os.path.join(HERE, "stress.mjs"), walker, root, str(n), base]
    try:
        walk = subprocess.run(
            command, capture_output=True, text=True, timeout=CELL_TIMEOUT_SECONDS, cwd=base, check=False
        )
    finally:
        open(stop, "w").close()
        swap_out, swap_err = swapper.communicate(timeout=60)
        os.unlink(stop)
    cell = {**env, "attack": attack, "walker": walker}
    if walk.returncode != 0 or swapper.returncode != 0:
        detail = (walk.stderr + swap_err)[-2000:]
        return {**cell, "kind": "error", "cell": f"{attack}/{walker}", "detail": detail}
    return {**cell, "kind": "stress", **json.loads(walk.stdout), "swapper": json.loads(swap_out)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--collector", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--node", default=shutil.which("node"))
    parser.add_argument("--n", type=int, default=DEFAULT_N)
    args = parser.parse_args()
    if not args.node:
        raise SystemExit("node not found; pass --node")
    os.makedirs(args.base, exist_ok=True)
    if os.listdir(args.base):
        raise SystemExit(f"--base must be empty: {args.base}")
    base = os.path.realpath(args.base)
    collector = os.path.realpath(args.collector)
    env = {"runner": f"{sys.platform}-{platform.machine()}"}
    records = run_inject(args.node, base, env)
    for attack, walkers in stress_cells(sys.platform).items():
        for walker in walkers:
            record = run_cell(args.node, collector, base, attack, walker, args.n, env)
            records.append(record)
            print(f"{attack} {walker}: {record.get('decoy', record['kind'])} decoy", file=sys.stderr)
    with open(args.out, "w") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")


if __name__ == "__main__":
    main()
