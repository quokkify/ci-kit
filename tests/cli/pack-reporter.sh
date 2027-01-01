#!/bin/sh
# Compile in a fresh directory outside pnpm's workspace. The caller owns cleanup.
set -eu
dest=${1:?expected an absolute, empty consumer directory}
case "$dest" in
  /*) ;;
  *) exit 2 ;;
esac
dest=$(cd "$dest" && pwd -P)
case "$dest/" in
  "$(pwd -P)/"*) echo "External reporter must be built outside the workspace" >&2; exit 2 ;;
esac
for package in packages/plugin-api plugins/builtin/junit; do
  pnpm --dir "$package" pack --pack-destination "$dest"
done
cp tests/cli/reporter/failure-share.mts "$dest/"
compiler="$PWD/node_modules/.bin/tsc"
cd "$dest"
printf '%s\n' '{"private":true,"type":"module"}' > package.json
npm install --offline --ignore-scripts --no-audit --no-fund \
  ./quokkify-ci-plugin-api-0.1.0.tgz ./quokkify-ci-plugin-junit-0.1.0.tgz
"$compiler" --strict --module NodeNext --target ES2022 --noEmitOnError failure-share.mts
