#!/usr/bin/env bash
set -eu
# shellcheck source=./tests/research/projen-vs-copier/lib.sh
. "$(dirname "$0")/lib.sh"
approach=copier
mkdir -p "$LOGS/copier"

scenario() (
  name=$1 mode=$2 variant=$3
  new_repo "$WORK/copier/$variant-$name-$mode"
  copier copy -r v1 --defaults -d project_name=consumer "$LAB/$variant" .
  commit "copy v1"
  edit "$name"
  copier update --defaults --skip-tasks --conflict="$mode" --vcs-ref v2 .
  show
  case "$name" in
    s5-rollback)
      commit "v2 with rejects"
      append_job
      rm "$ci.rej"
      commit "resolve by preserving both jobs"
      code=0
      copier update --defaults --skip-tasks --conflict=rej --vcs-ref v1 . || code=$?
      echo "downgrade exit=$code"
      show ;;
    s6-idem)
      commit "v2"
      copier update --defaults --skip-tasks --conflict=rej --vcs-ref v2 .
      show ;;
  esac
)

for name in "${scenarios[@]}"; do
  scenario "$name" rej tmpl-repo > "$LOGS/copier/$name-rej.log" 2>&1
done
for name in s2a-disjoint s2b-adjacent s3-conflict s4-deleted-readme; do
  scenario "$name" inline tmpl-repo > "$LOGS/copier/$name-inline.log" 2>&1
done
for name in s1-clean s2a-disjoint s2b-adjacent s4-deleted-readme; do
  scenario "$name" rej tmpl-repo-noskip > "$LOGS/copier/noskip-$name-rej.log" 2>&1
done
