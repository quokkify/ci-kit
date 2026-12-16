#!/usr/bin/env python3
"""Experimental whole-file digest model for managed and scaffold files.

Usage (cwd = consumer repo):
  hmode.py apply <render_dir>   # apply rendered files per mode map
  hmode.py accept <relpath>      # after manual resolution: record current file hash

State: .cikit/state.json maps managed path -> sha256 of last accepted generation.
managed: replace only if current file hash == stored generation hash;
         missing file with no recorded hash = first adoption (create);
         missing with recorded hash returns 1. A mismatched digest also writes .rej.
scaffold: create whenever absent; otherwise never touched.
"""
import hashlib
import json
import sys
from pathlib import Path

MODES = {
    ".github/workflows/ci.yml": "managed",
    ".github/renovate.json": "managed",
    "README.md": "scaffold",
}
STATE = Path(".cikit/state.json")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main() -> int:
    cmd = sys.argv[1]
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if cmd == "accept":
        rel = sys.argv[2]
        state[rel] = sha(Path(rel).read_bytes())
        STATE.parent.mkdir(exist_ok=True)
        STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
        print(f"accepted {rel}")
        return 0
    assert cmd == "apply", cmd
    render = Path(sys.argv[2])
    conflicts = []
    for rel in sorted(MODES):
        mode = MODES[rel]
        new = (render / rel).read_bytes()
        cur = Path(rel)
        if mode == "scaffold":
            if cur.exists():
                print(f"scaffold {rel}: exists, untouched")
            else:
                cur.parent.mkdir(parents=True, exist_ok=True)
                cur.write_bytes(new)
                print(f"scaffold {rel}: created")
            continue
        if not cur.exists() and rel not in state:
            cur.parent.mkdir(parents=True, exist_ok=True)
            cur.write_bytes(new)
            state[rel] = sha(new)
            print(f"managed {rel}: first adoption, created")
            continue
        if not cur.exists():
            conflicts.append(rel)
            print(f"CONFLICT managed {rel}: file missing but was generated before")
            continue
        if sha(cur.read_bytes()) == state.get(rel):
            if cur.read_bytes() == new:
                print(f"managed {rel}: already at target")
            else:
                cur.write_bytes(new)
                print(f"managed {rel}: updated")
            state[rel] = sha(new)
        else:
            rej = Path(rel + ".rej")
            rej.parent.mkdir(parents=True, exist_ok=True)
            rej.write_bytes(new)
            conflicts.append(rel)
            print(f"CONFLICT managed {rel}: local edits vs last generation -> {rej}")
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    if conflicts:
        print(f"apply finished with conflicts: {conflicts}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
