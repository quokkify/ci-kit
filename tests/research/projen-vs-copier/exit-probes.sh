#!/usr/bin/env bash
set -eu
# shellcheck source=./tests/research/projen-vs-copier/lib.sh
. "$(dirname "$0")/lib.sh"
approach=probes
for mode in rej inline; do
  for name in s1-clean s2a-disjoint s2b-adjacent s3-conflict s4-deleted-readme; do
    new_repo "$WORK/probes/$name-$mode"
    copier copy -r v1 --defaults -d project_name=consumer "$LAB/tmpl-repo" .
    commit "copy v1"
    edit "$name"
    code=0
    copier update --defaults --skip-tasks --conflict="$mode" --vcs-ref v2 . || code=$?
    rejects=$(find .github -name '*.rej' | wc -l | tr -d ' ')
    markers=$(grep -c '^<<<<<<<' "$ci" || true)
    echo "$name ($mode): exit=$code workflow-rejects=$rejects markers=$markers" >> "$LOGS/copier/exit-probes.log"
    if [ "$code" -ne 0 ]; then exit "$code"; fi
  done
done
cat "$LOGS/copier/exit-probes.log"
