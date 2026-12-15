#!/usr/bin/env bash
# Build the pack reports locally and put them on the gh-pages branch. HTML is never built in CI.
#
#   tools/reports/publish.sh [--push] [<pack id> ...]     (no ids: every packwiz or Riven pack under packs/)
#
# Uses a git worktree of gh-pages at tools/local/.cache/gh-pages (created on first run, from
# origin/gh-pages if it exists, else as a new orphan branch). For each pack it runs
# pack-report.sh into <worktree>/<id>/ (install cache: tools/local/.cache/pack-report/<id>),
# rewrites the site index, and commits in the worktree. Nothing leaves this machine unless
# --push is given; without it, the push command is printed. GitHub Pages must serve the
# gh-pages branch (Settings > Pages > Deploy from a branch).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERE="$ROOT/tools/reports"
SITE="$ROOT/tools/local/.cache/gh-pages"
CACHE="$ROOT/tools/local/.cache/pack-report"
BRANCH=gh-pages
note() { printf '[publish] %s\n' "$*"; }
die() { printf '[publish] %s\n' "$*" >&2; exit 1; }

push=0; ids=()
for a in "$@"; do
  case "$a" in
    --push) push=1 ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    -*) die "unknown option $a" ;;
    *) ids+=("$a") ;;
  esac
done
if [ "${#ids[@]}" = 0 ]; then
  for d in "$ROOT"/packs/*/; do
    [ -f "$d/pack.toml" ] || [ -f "$d/riven.json" ] || continue
    ids+=("$(basename "$d")")
  done
fi
[ "${#ids[@]}" -gt 0 ] || die "no packs found under packs/"
for id in "${ids[@]}"; do
  pd="$ROOT/packs/$id"
  if [ -f "$pd/pack.toml" ] && [ -f "$pd/riven.json" ]; then die "packs/$id has both pack.toml and riven.json"; fi
  [ -f "$pd/pack.toml" ] || [ -f "$pd/riven.json" ] || die "no pack packs/$id (needs pack.toml or riven.json)"
done

# the gh-pages worktree
git -C "$ROOT" worktree prune
if [ ! -e "$SITE/.git" ]; then
  mkdir -p "$(dirname "$SITE")"
  git -C "$ROOT" fetch --quiet origin "$BRANCH" 2>/dev/null || true
  if git -C "$ROOT" show-ref --verify --quiet "refs/heads/$BRANCH"; then
    git -C "$ROOT" worktree add --quiet "$SITE" "$BRANCH"
  elif git -C "$ROOT" show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
    git -C "$ROOT" worktree add --quiet -b "$BRANCH" "$SITE" "origin/$BRANCH"
  else
    note "creating the $BRANCH branch (orphan)"
    git -C "$ROOT" worktree add --quiet --orphan -b "$BRANCH" "$SITE"
  fi
fi
[ "$(git -C "$SITE" branch --show-current)" = "$BRANCH" ] || die "$SITE is not on $BRANCH"
[ -z "$(git -C "$SITE" status --porcelain)" ] || die "$SITE has uncommitted changes; commit or clean them first"
if git -C "$SITE" rev-parse --verify --quiet "@{upstream}" >/dev/null; then
  git -C "$SITE" pull --quiet --ff-only || die "$BRANCH has diverged from origin; resolve it in $SITE"
fi

for id in "${ids[@]}"; do
  [ -z "$(git -C "$ROOT" status --porcelain -- "packs/$id")" ] \
    || note "warning: packs/$id has uncommitted changes; the report shows them and says so"
  rm -rf "${SITE:?}/$id.tmp"
  "$HERE/pack-report.sh" "$ROOT/packs/$id" "$SITE/$id.tmp" "$CACHE/$id"
  rm -rf "${SITE:?}/$id"; mv -f "$SITE/$id.tmp" "$SITE/$id"
done

repo="$(git -C "$ROOT" remote get-url origin 2>/dev/null | sed -E 's#^(https://github\.com/|git@github\.com:)##; s#\.git$##')"
python3 -B -I "$HERE/pages_index.py" "$SITE" ${repo:+--repo "$repo"}

git -C "$SITE" add -A
if git -C "$SITE" diff --cached --quiet; then
  note "no changes to publish"
else
  git -C "$SITE" commit --quiet -m "reports: ${ids[*]} at $(git -C "$ROOT" rev-parse --short HEAD)"
  note "committed on $BRANCH: $(git -C "$SITE" log --oneline -1)"
fi
note "preview: $SITE/index.html"
if [ "$push" = 1 ]; then
  git -C "$SITE" push --quiet -u origin "$BRANCH"
  note "pushed $BRANCH"
elif [ -n "$(git -C "$SITE" log --oneline "origin/$BRANCH..HEAD" 2>/dev/null || echo unpushed)" ]; then
  note "not pushed; to publish: git -C $SITE push -u origin $BRANCH   (or rerun with --push)"
fi
