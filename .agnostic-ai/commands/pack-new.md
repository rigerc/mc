---
name: pack-new
description: Start a new modpack - interview for the brief, create packs/<id>/ with mcdev, plan the base mod list as beads issues, then add mods in reviewed batches.
argument-hint: "<pack-id> [one-line brief]"
---

Create a new modpack. Arguments (the text after the command name): first word the pack id (lowercase letters, digits, `-`, `_`), the rest an optional brief.

1. **Brief.** Ask the user, in one round of questions (skip what the brief already answers):
   - theme and the play loop it should support (tech, magic, exploration, building, skyblock, ...);
   - solo, small group or public server; target hardware (RAM, GPU) and the FPS/TPS budget;
   - shaders, Distant Horizons, other visual mods: yes or no;
   - quest book: Questlog (`qg-questlog` skill), Boundless: Quests (`qg-boundless`) or none;
   - Minecraft and NeoForge version (default: those of the existing pack, NeoForge 1.21.1);
   - mods that must or must not be in it.
   - **backend:** `packwiz` or `Riven` (ask explicitly; there is no default). In a non-interactive run `--format` is required.
2. **Create** the pack: `tools/local/mcdev.sh new-pack <id> --format <packwiz|riven> [--name "<name>"] [--from <existing id>]`. Never hand-write `pack.toml`/`index.toml` or `riven.json`. A Riven pack is authored with native Riven commands (`riven add/remove/update/bump`), not by importing a packwiz pack.
3. **Plan the base list** before adding anything. Use the `mod-scout` agent to research candidates per area (performance and fixes, the core theme, quality of life, worldgen, UI and recipe viewer, the quest mod). Present one table per area: mod, why, Modrinth/CurseForge slug, side, dependencies, known conflicts. Prefer one mod per job; call out overlaps. Wait for the user's approval.
4. **Track it**: one beads epic for the pack, one issue per area (`bd create ... --parent=<epic>`), with the approved mods in the description.
5. **Add in batches** with the `/pack-add` workflow, one area at a time (`packwiz` skill for packwiz packs, native `riven add` for Riven packs), running `tools/local/mcdev.sh update-test` and `tools/local/mcdev.sh riven-check` after each batch. Close each area's issue when its batch passes.
6. **Finish** with `tools/local/mcdev.sh check` and `tools/local/mcdev.sh report`. Once the initial mod and config choices are in place, run `/pack-docs <id>` to write pack-specific `packs/<id>/AGENTS.md` guidance. Offer `/pack-test` (it launches the game only if the user says so).

Rules: only mods with a NeoForge build for the pack's Minecraft version; never invent project or file IDs; set `side` deliberately; no commits or pushes unless the user asks.
