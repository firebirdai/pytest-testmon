#!/usr/bin/env bash
# Regenerates this directory from the server's API document: generate.sh <openapi.json> [<output directory>]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
document=$1
out=${2:-$here}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
generator=(openapi-python-client)
command -v openapi-python-client > /dev/null || generator=(uvx --from openapi-python-client==0.29.0 openapi-python-client)
"${generator[@]}" generate --path "$document" --meta none --output-path "$work/wire" --fail-on-warning
mkdir -p "$out"
find "$out" -mindepth 1 -maxdepth 1 ! -name generate.sh ! -name run.py -exec rm -rf {} +
cp -R "$work/wire/." "$out/"
find "$out" -name '.ruff_cache' -prune -exec rm -rf {} +
