#!/usr/bin/env bash
set -eu
# shellcheck source=./tests/research/projen-vs-copier/lib.sh
. "$(dirname "$0")/lib.sh"
approach=projen
mkdir -p "$LOGS/projen"

synth() {
  step "synth $1"
  TMPL_VERSION="$1" ./node_modules/.bin/tsx .projenrc.ts
  echo "synth exit=0"
}

for name in "${scenarios[@]}"; do
  {
    new_repo "$WORK/projen/$name"
    cp "$ROOT/projen-tmpl/.projenrc.ts" .
    echo '{"name":"consumer","private":true,"dependencies":{"projen":"0.105.37","tsx":"4.23.16"}}' > package.json
    echo node_modules > .gitignore
    npm install --no-fund --no-audit
    synth v1
    commit "synth v1"
    ls -l "$ci" .github/renovate.json README.md
    edit "$name"
    synth v2
    show
    case "$name" in
      s5-rollback) commit "v2"; synth v1; show ;;
      s6-idem) commit "v2"; synth v2; show ;;
    esac
  } > "$LOGS/projen/$name.log" 2>&1
done
