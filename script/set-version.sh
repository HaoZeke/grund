#!/usr/bin/env bash
# Writes a release version into every file that states it.
set -euo pipefail

version=${1:?usage: script/set-version.sh X.Y.Z}
version=${version#v}
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || {
  echo "not a version: $version" >&2
  exit 1
}
cd "$(dirname "$0")/.."

for file in pyproject.toml pixi.toml; do
  sed -i -E "s|^version = \"[^\"]*\"|version = \"$version\"|" "$file"
  grep -qxF "version = \"$version\"" "$file"
done
for file in app/grund app/hall evalset/grund_eval indexer/grund_index; do
  sed -i -E "s|^__version__ = \"[^\"]*\"|__version__ = \"$version\"|" "$file/__init__.py"
  grep -qxF "__version__ = \"$version\"" "$file/__init__.py"
done
