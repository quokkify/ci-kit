#!/usr/bin/env bash
set -eu
# shellcheck source=./tests/research/projen-vs-copier/lib.sh
. "$(dirname "$0")/lib.sh"
for variant in tmpl-repo tmpl-repo-noskip; do
  new_repo "$LAB/$variant"
  mkdir -p .github/workflows
  cp "$ROOT/../../../modules/core/template/{{ _copier_conf.answers_file }}.jinja" .
  for v in v1 v2; do
    cp "$ROOT/$variant/$v/copier.yml.in" copier.yml
    for f in README.md .github/workflows/ci.yml .github/renovate.json; do
      cp "$ROOT/tmpl-repo/$v/$f.in" "$f"
    done
    commit "template $v"
    git tag "$v"
  done
done
cd "$LAB"
for v in v1 v2; do
  copier copy -r "$v" --defaults -d project_name=consumer "$LAB/tmpl-repo" "$LAB/renders/$v"
done
