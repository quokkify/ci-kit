# Pass criteria

These criteria were fixed before the first stress run on 16 December 2026, and CI applies them unchanged. [`summarize.py`](summarize.py) applies them to the driver's results.

- **N:** 10,000 walks per stress cell (`DEFAULT_N` in [`driver.py`](driver.py)). The full run took 30 seconds on an Apple Silicon laptop and 8 seconds in Linux Docker, so a hosted runner should finish in a few minutes.
- **Candidates:** `chdir` on every platform, plus `proc` on Linux.
- **Attacks:** A1, A2 and A3 run as stress, with a second process swapping in a tight loop. A1, A2, A3 and A5 run as deterministic injection at every hook point of every walker.
- **Decoy read:** a walk counts as a decoy read if any bytes it read contain the decoy marker, even when the walk aborts afterwards.

## Fail the job

- A candidate reads a decoy in any injected case or stress walk.
- The shipped Python collector reads a decoy.
- A cell crashes. This includes a walker that calls `process.cwd()` during a walk.

## Warn only

A warning means the run could not demonstrate the property. It does not mean the candidate failed, and a stochastic miss must not turn the job red.

- No positive control reads a decoy under an attack. The controls are `naive`, `chdir-noverify` and `path-check` for A1, `chdir-noverify` for A2 and `chdir-follow` for A3.
- A candidate never aborts under an attack, so the swaps may have missed it.
- An injected control never reads a decoy.
- A primitive check returns something other than the expected value.
- The swapper fails to restore the tree.
