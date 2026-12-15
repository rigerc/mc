---
name: pack-release
description: Prepare a pack release - bump the version, write a changelog from git history, run every check, and stop before any tag, push or upload.
argument-hint: "[pack id] [patch|minor|major|<version>]"
---

Prepare a release of the pack named after the command, with the bump given there (default: patch; ask which pack if there are several).

1. **State**: current version (`pack.toml` `version`), last release (latest git tag for this pack, else the last commit that changed `version`), uncommitted changes under `packs/<id>/` (stop and ask if any are unrelated to the release).
2. **Checks**, all must pass: `tools/local/mcdev.sh check`, `tools/local/mcdev.sh update-test`, `tools/local/mcdev.sh riven-check`. Offer `/pack-test` with a launch if nothing was played since the last change.
3. **Changelog** from `git log` and `git diff <last release>.. -- packs/<id>/`: mods added, removed and updated (name and old to new version, read from the `.pw.toml` files), config changes worth telling players, quest book changes, loader or Minecraft changes. Write it for players, newest first, into `packs/<id>/CHANGELOG.md` (create it if missing) and show it.
4. **Bump** `version` in `packs/<id>/pack.toml` (the only hand edit allowed there), then `packwiz refresh` in the pack folder.
5. **Stop and hand over**: list changed files and the exact commands for the user to run (commit, tag `<id>-v<version>`, push; CI then builds the CurseForge pack and server zip). Also offer `tools/reports/publish.sh <id>` for the report site (it commits only on the local `gh-pages` worktree; `--push` only if asked). Do not commit, tag, push, publish or upload anything unless the user explicitly asks.
