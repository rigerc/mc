#!/usr/bin/env bash
# Print the pack folders in this repo as a JSON array for a workflow matrix:
# "packwiz" (the primary pack) plus every packs/<id> that has a pack.toml.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
{
  [ -f packwiz/pack.toml ] && echo packwiz
  for f in packs/*/pack.toml; do
    [ -f "$f" ] && dirname "$f"
  done
  true
} | jq -R . | jq -sc .
