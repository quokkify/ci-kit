"""Run the YAML shadow scripts of every command against the TypeScript bundle."""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from compare_commands import ROOT, load_commands

# Above the 160 seconds that the Node shadow allows its own reference run.
TIMEOUT = 300


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args(argv)
    node = shutil.which("node")
    if not node or not args.bundle.is_file():
        print("Node.js and the bundle are required", file=sys.stderr)
        return 2
    failed = []
    scripts = 0
    with tempfile.TemporaryDirectory() as directory:
        shim = Path(directory) / "ci-kit"
        shim.write_text(f'#!/bin/sh\nexec {shlex.join([node, str(args.bundle.resolve())])} "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        env = {**os.environ, "PATH": directory + os.pathsep + os.environ["PATH"]}
        for module in load_commands().values():
            for script in module.SHADOWS:
                scripts += 1
                print(f"Running {script}", flush=True)
                try:
                    result = subprocess.run(
                        [sys.executable, str(ROOT / script)], cwd=ROOT, env=env, timeout=TIMEOUT,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    )
                except subprocess.TimeoutExpired as error:
                    print((error.stdout or b"").decode(errors="replace"), end="")
                    print(f"{script} did not finish in {TIMEOUT} seconds", flush=True)
                    failed.append(script)
                    continue
                output = result.stdout.decode(errors="replace")
                print(output, end="", flush=True)
                # The shadow scripts are advisory and exit 0 even when the comparison fails.
                if result.returncode or "::warning" in output:
                    failed.append(script)
    if not scripts:
        print("No shadow script ran", file=sys.stderr)
        return 1
    for script in failed:
        print(f"Shadow comparison failed: {script}", file=sys.stderr)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
