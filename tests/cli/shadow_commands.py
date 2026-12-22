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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args(argv)
    node = shutil.which("node")
    if not node or not args.bundle.is_file():
        print("Node.js and the bundle are required", file=sys.stderr)
        return 2
    failed = []
    with tempfile.TemporaryDirectory() as directory:
        shim = Path(directory) / "ci-kit"
        shim.write_text(f'#!/bin/sh\nexec {shlex.join([node, str(args.bundle.resolve())])} "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        env = {**os.environ, "PATH": directory + os.pathsep + os.environ["PATH"]}
        for module in load_commands().values():
            for script in module.SHADOWS:
                result = subprocess.run(
                    [sys.executable, str(ROOT / script)], cwd=ROOT, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                )
                print(result.stdout, end="", flush=True)
                # The shadow scripts are advisory and exit 0 even when the comparison fails.
                if result.returncode or "::warning" in result.stdout:
                    failed.append(script)
    for script in failed:
        print(f"Shadow comparison failed: {script}", file=sys.stderr)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
