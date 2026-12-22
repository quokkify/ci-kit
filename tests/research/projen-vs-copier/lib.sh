#!/usr/bin/env bash
# Shared variables are consumed by the scenario scripts.
set -eu
# shellcheck disable=SC2034
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck disable=SC2034
WORK="${LAB:?Start with run.sh}/runs"
# shellcheck disable=SC2034
LOGS="$LAB/logs"
ci=.github/workflows/ci.yml

copier() { uvx copier@9.19.1 "$@"; }
step() { echo "=== $* ==="; }

new_repo() {
  mkdir -p "$(dirname "$1")"
  mkdir "$1"
  cd "$1"
  git init -q .
  git config user.name Fixture
  git config user.email fixture@example.invalid
}

commit() {
  git add -A
  if ! git diff --cached --quiet; then git commit -qm "$1"; fi
}

append_job() {
  cat >> "$ci" <<'JOB'
  deploy-check:
    name: Deploy check
    runs-on: ubuntu-latest
    steps:
      - run: echo consumer-owned
JOB
}

edit() {
  case "$1" in
    s1-clean|s6-idem) return ;;
    s2a-disjoint)
      sed -e 's/^name: CI (ci-kit)$/name: CI (consumer)/' -e 's/^name: ci$/name: CI (consumer)/' "$ci" > "$ci.new"
      grep -q '^name: CI (consumer)$' "$ci.new"
      mv -f "$ci.new" "$ci" ;;
    s2b-adjacent|s5-rollback)
      if [ "${approach:?missing approach}" = projen ]; then
        if append_job; then echo "Unexpected writable workflow" >&2; exit 1; fi
      else
        append_job
      fi
      echo "Consumer custom line." >> README.md ;;
    s3-conflict)
      sed 's|validate.yml@.*|validate.yml@cccccccccccccccccccccccccccccccccccccccc # local-pin|' "$ci" > "$ci.new"
      grep -q local-pin "$ci.new"
      mv -f "$ci.new" "$ci" ;;
    s4-deleted-readme) rm README.md ;;
    *) exit 2 ;;
  esac
  commit "consumer edit $1"
  git show --stat --oneline HEAD
}

show() {
  step "git status"
  git status --porcelain
  git diff HEAD --stat
  for f in "$ci" .github/renovate.json README.md "$ci.rej" README.md.rej .cikit/state.json; do
    if [ -f "$f" ]; then echo "--- $f"; cat "$f"; fi
  done
}

# shellcheck disable=SC2034
scenarios=(s1-clean s2a-disjoint s2b-adjacent s3-conflict s4-deleted-readme s5-rollback s6-idem)
