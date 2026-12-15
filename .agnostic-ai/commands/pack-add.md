---
name: pack-add
description: Add mods to a pack safely - find and verify candidates (NeoForge build, side, dependencies, CurseForge download rules), add them with packwiz, refresh and run update-test.
argument-hint: "<mods or a goal, e.g. 'a minimap' or 'sodium-extra jade'> [--pack <id>]"
---

Add to the pack the mods or goal given after the command name (with `--pack <id>` if given).

Use the `packwiz` skill. Work in the pack folder (`packs/<id>/`; ask which pack if there are several and none is named).

1. **Find candidates.** For a goal rather than named mods, use the `mod-scout` agent and show the user two or three options with trade-offs; wait for a pick. For named mods, confirm the exact project (slug and author) before adding.
2. **Verify each mod** before adding:
   - a NeoForge build exists for the pack's Minecraft version (`pack.toml` `[versions]`);
   - it is not already in the pack and does not duplicate a mod's job (`grep -il <name> mods/*.pw.toml`);
   - required dependencies, and known incompatibilities with mods already present;
   - `side`: client-only (UI, shaders, minimaps), server-only, or both;
   - CurseForge-only mods: whether the author allows third-party downloads. If not, `mcdev` will need the jar in `tools/local/manual/`; tell the user the exact URL and file name.
3. **Add** with packwiz, preferring Modrinth: `packwiz modrinth add <slug>` (or `--project-id <id> --version-id <id>` to pin a NeoForge build when the latest is for another loader; known case: `boundless-quests`), else `packwiz curseforge add <slug>`. Accept dependency prompts only after reading them. Never write `.pw.toml` files by hand or invent IDs.
4. **Check**: `packwiz refresh`, then `tools/local/mcdev.sh update-test` and `tools/local/mcdev.sh riven-check` (dependency, conflict and wrong-loader check). Fix or report every finding.
5. **Report** what was added (name, version, side, source), dependencies pulled in, and anything skipped and why. Do not launch the game unless asked; suggest `/pack-test`.
