#!/usr/bin/env bash
# Print pack folders as a JSON array for a workflow matrix.
# Usage: list-packs.sh [--backend packwiz|riven|all] (default: all)
# A pack is packwiz (pack.toml) or Riven (riven.json); a folder with both is an error.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
want="${1:-}"
[ "$want" != "--backend" ] || { want="${2:-all}"; }
[ -n "$want" ] || want=all
case "$want" in packwiz|riven|all) ;; *) echo "list-packs: unknown backend '$want'" >&2; exit 2 ;; esac
{
  for d in packs/*/; do
    [ -d "$d" ] || continue
    pw=0; rv=0
    [ -f "$d/pack.toml" ] && pw=1
    [ -f "$d/riven.json" ] && rv=1
    [ $((pw+rv)) -eq 0 ] && continue
    if [ $((pw+rv)) -eq 2 ]; then echo "list-packs: $d has both pack.toml and riven.json" >&2; exit 2; fi
    backend=packwiz; [ "$rv" -eq 1 ] && backend=riven
    [ "$want" = all ] || [ "$want" = "$backend" ] || continue
    printf '%s\n' "${d%/}"
  done
  true
} | sort -u | jq -R . | jq -sc .
