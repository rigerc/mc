---
name: pack-add
description: Add mods to a pack safely - find and verify candidates (NeoForge build, side, dependencies, CurseForge download rules), add them with packwiz, refresh and run update-test.
argument-hint: "<mods or a goal, e.g. 'a minimap' or 'sodium-extra jade'> [--pack <id>]"
---

Add to the pack the mods or goal given after the command name (with `--pack <id>` if given).

Work in the pack folder (`packs/<id>/`; ask which pack if there are several and none is named). Detect the backend by marker (`pack.toml` = packwiz, `riven.json` = Riven; a pack with both is an error). If you are creating a new pack as part of this flow and no marker exists, **ask "packwiz or Riven?"** (no silent default).

1. **Find candidates.** For a goal rather than named mods, use the `mod-scout` agent and show the user two or three options with trade-offs; wait for a pick. For named mods, confirm the exact project (slug and author) before adding.
2. **Verify each mod** before adding:
   - a NeoForge build exists for the pack's Minecraft version (packwiz: `pack.toml` `[versions]`; Riven: `riven.json` `minecraft`/`loader`);
   - it is not already in the pack and does not duplicate a mod's job (packwiz: `grep -il <name> mods/*.pw.toml`; Riven: `riven list` / inspect `riven.json` content ids);
   - required dependencies, and known incompatibilities with mods already present;
   - `side`: client-only (UI, shaders, minimaps), server-only, or both;
   - CurseForge-only mods: whether the author allows third-party downloads. If not, `mcdev` will need the jar in `tools/local/manual/` (packwiz) or the user must supply it; tell the user the exact URL and file name.
3. **Add** with the pack's native tool (never hand-edit `.pw.toml` or `riven.json`):
   - packwiz (use the `packwiz` skill): prefer Modrinth `packwiz modrinth add <slug>` (or `--project-id <id> --version-id <id>` to pin a NeoForge build when the latest is for another loader; known case: `boundless-quests`), else `packwiz curseforge add <slug>`. Accept dependency prompts only after reading them.
   - Riven: `riven add <query-or-slug> --side <client|server|both>` (resolve the exact project first; `riven search <name> --json` helps). Accept dependency changes only after reading them.
4. **Check**: for packwiz run `packwiz refresh`; then `tools/local/mcdev.sh update-test` and `tools/local/mcdev.sh riven-check` (dependency, conflict and wrong-loader check). Fix or report every finding.
5. **Report** what was added (name, version, side, source), dependencies pulled in, and anything skipped and why. Do not launch the game unless asked; suggest `/pack-test`.
