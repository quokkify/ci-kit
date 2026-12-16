#!/usr/bin/env bash
set -eu
# shellcheck source=./tests/research/projen-vs-copier/lib.sh
. "$(dirname "$0")/lib.sh"
approach="hash"
mkdir -p "$LOGS/hash"
model="$ROOT/bin/hmode.py"

apply() {
  code=0
  python3 "$model" apply "$LAB/renders/$1" || code=$?
  echo "apply $1 exit=$code"
  if [ "$code" -ne 0 ]; then
    [ "$code" -eq 1 ] && [ -f "$ci.rej" ] || exit "$code"
  fi
}

for name in "${scenarios[@]}"; do
  {
    new_repo "$WORK/hash/$name"
    apply v1
    commit "apply v1"
    edit "$name"
    apply v2
    show
    case "$name" in
      s5-rollback)
        cp "$ci.rej" "$ci"
        append_job
        rm "$ci.rej"
        python3 "$model" accept "$ci"
        commit "accept v2 with consumer job"
        apply v1
        show
        apply v1 ;;
      s6-idem) commit "v2"; apply v2; show ;;
    esac
  } > "$LOGS/hash/$name.log" 2>&1
done
