# Node directory-walk probe

This harness checks whether a pure-Node directory walk keeps the containment that the [Python JUnit collector](../../../actions/junit-step-summary/junit_step_summary.py) provides: no symlink is followed and no file outside the root is read. It ships nothing. The findings are in [the research note](../../../docs/research/node-dirfd.md), and [`criteria.md`](criteria.md) defines a pass.

## Files

| File                                           | Role                                                                                                                                                |
| ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`walker.mjs`](walker.mjs)                     | Candidates `chdir` and `proc` (Linux), plus the controls `chdir-noverify`, `chdir-follow`, `naive` and `path-check`, which each drop one protection |
| [`fixture.mjs`](fixture.mjs)                   | Builds the dummy tree and the decoys outside its root, defines attacks A1–A5 and classifies outcomes                                                |
| [`inject.mjs`](inject.mjs)                     | Deterministic checks: kernel and Node primitives, then every attack injected at every hook point                                                    |
| [`stress.mjs`](stress.mjs)                     | Runs one walker repeatedly while the swapper attacks                                                                                                |
| [`swapper.py`](swapper.py)                     | The attacker. Exchanges a path with a symlink atomically where the OS supports it, or moves a directory out of the root and back                    |
| [`collector_control.py`](collector_control.py) | Runs the shipped Python collector under the same stress                                                                                             |
| [`driver.py`](driver.py)                       | Runs everything and writes one JSON record per line                                                                                                 |
| [`summarize.py`](summarize.py)                 | Judges the records against the criteria, prints a Markdown report and exits 1 on failure                                                            |

The attacks:

- **A1:** swaps the intermediate directory with a symlink to a decoy directory.
- **A2:** moves the directory under a decoy parent.
- **A3:** swaps a report file with a symlink to a decoy file.
- **A5:** deletes the directory, possibly while it is the working directory.

The fixture writes every decoy itself. They contain only a marker string.

## Run

Use Node 24 or newer and Python 3.9 or newer. Run from the repository root, and give `--base` a path to a new directory, because the driver refuses a non-empty one. Every write stays under that directory.

```sh
base=$(mktemp -d)
python3 -I tests/research/node-dirfd/driver.py --base "$base/run" \
  --collector actions/junit-step-summary/junit_step_summary.py --out "$base/results.jsonl"
python3 -I tests/research/node-dirfd/summarize.py "$base/results.jsonl"
```

To run on Linux from a macOS host, copy Node from `node:24-slim` into `python:3.12-slim`, because the Node image has no Python:

```sh
base=$(mktemp -d)
cid=$(docker create node:24-slim) && docker cp "$cid:/usr/local/bin/node" "$base/node" && docker rm "$cid"
docker run --rm --network none -v "$PWD:/repo:ro" -v "$base:/out" -w /repo python:3.12-slim sh -c '
  python -I tests/research/node-dirfd/driver.py --base /tmp/run --node /out/node \
    --collector actions/junit-step-summary/junit_step_summary.py --out /out/results.jsonl &&
  python -I tests/research/node-dirfd/summarize.py /out/results.jsonl'
```

CI runs the same two commands on x64 Linux, arm64 Linux and macOS in [`node-dirfd.yml`](../../../.github/workflows/node-dirfd.yml).
