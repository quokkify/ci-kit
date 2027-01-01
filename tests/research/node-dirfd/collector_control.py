"""Control: run the shipped Python collector's scan and read functions under the same stress.

Usage: python3 -I collector_control.py <collector.py> <root> <n>

The sequence matches main(): open the workspace, open the working directory beneath it, call
scan_files, then read_regular_file for each match. A walk counts as DECOY if any bytes read
contain the decoy marker, even when a later step aborts.
"""

import importlib.util
import json
import os
import sys
import time
from types import ModuleType

MARKER = b"DECOY"
PATTERN = "test-results/**/*.xml"


def load(collector: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location("junit_step_summary", collector)
    module = importlib.util.module_from_spec(spec)
    sys.modules["junit_step_summary"] = module  # dataclasses resolve the module by name
    spec.loader.exec_module(module)
    return module


def walk(module: ModuleType, root: str, out: list) -> None:
    workspace = os.open(root, os.O_RDONLY | os.O_CLOEXEC | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        workdir = module.open_relative_directory(workspace, ())
        try:
            files = module.scan_files(
                workdir, [module.compile_glob(PATTERN)], module.scan_plans([PATTERN]), 200, 100000, 64
            )
            for parts in files:
                out.append(module.read_regular_file(workdir, parts, 10485760))
        finally:
            os.close(workdir)
    finally:
        os.close(workspace)


def main() -> None:
    collector, root, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
    module = load(collector)
    counts = {"clean": 0, "clean_full": 0, "abort": 0, "decoy": 0}
    reasons: dict = {}
    start = time.monotonic()
    for _ in range(n):
        out: list = []
        abort = None
        try:
            walk(module, root, out)
        except (OSError, module.SummaryError) as exc:
            abort = os.strerror(exc.errno) if isinstance(exc, OSError) and exc.errno else str(exc)
        if any(MARKER in raw for raw in out):
            counts["decoy"] += 1
            result = "DECOY" + (f"(then abort {abort})" if abort else "")
        elif abort:
            counts["abort"] += 1
            result = f"ABORT({abort})"
        else:
            counts["clean"] += 1
            counts["clean_full"] += len(out) == 4
            continue
        reasons[result] = reasons.get(result, 0) + 1
    ms = round((time.monotonic() - start) * 1000)
    runtime = f"python {sys.version.split()[0]}"
    print(json.dumps({"walker": "python", "runtime": runtime, "n": n, **counts, "ms": ms, "reasons": reasons}))


if __name__ == "__main__":
    main()
