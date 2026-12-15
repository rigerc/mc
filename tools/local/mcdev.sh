#!/usr/bin/env bash
# Repo wrapper for the mcdev skill (.agnostic-ai/skills/mcdev/scripts/mcdev.sh).
# This repo keeps mcdev's per-project state here in tools/local/: .cache/, manual/, local.env, defaults/.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export MCDEV_ROOT="${MCDEV_ROOT:-$ROOT}"
export MCDEV_HOME="${MCDEV_HOME:-$ROOT/tools/local}"
exec bash "$ROOT/.agnostic-ai/skills/mcdev/scripts/mcdev.sh" "$@"
