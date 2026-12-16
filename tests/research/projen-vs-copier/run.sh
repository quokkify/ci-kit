#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
if [ "$(id -u)" = 0 ]; then
  echo "Run as a regular user to observe read-only file permissions" >&2
  exit 1
fi
export TMPDIR LAB
TMPDIR="$(python3 -c 'import os,tempfile; print(os.path.realpath(tempfile.gettempdir()))')"
LAB=$(mktemp -d "$TMPDIR/ci-kit-research.XXXXXXXX")
echo "Research workspace: $LAB"
# Use isolated Git configuration for the synthetic repositories.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
for script in setup run-copier run-projen run-hash exit-probes; do
  bash "$script.sh"
done
echo "Review $LAB/logs and $LAB/runs"
