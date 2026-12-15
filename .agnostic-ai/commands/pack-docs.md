---
name: pack-docs
description: Create or update a pack-specific AGENTS.md with verified guidance about its design, mods, configs, quests and maintenance.
argument-hint: "[pack id]"
---

Create or update `packs/<id>/AGENTS.md` for the named pack (default: the only pack; ask which one if there are several).

1. **Inspect the pack** before writing: `pack.toml`, `.pw.toml` files, config and quest-book layout, existing `AGENTS.md` or README, and relevant pack-specific choices in the repo. Use the `packwiz` skill for pack conventions. Treat files as evidence; do not infer intended gameplay or undocumented compatibility from mod names alone.
2. **Document verified pack-specific guidance** that helps someone maintain this pack:
   - pack identity, intended play loop and audience, if established in existing documentation or confirmed by the user;
   - key mods and integrations, including meaningful dependencies, overlaps or constraints evident from the pack;
   - where important configs and quest books live, and any pack-specific authoring conventions;
   - routine maintenance and validation commands, with `--pack <id>` where needed.
3. Keep it concise and actionable. Do not copy root `AGENTS.md` rules or general skill instructions. Preserve useful existing content and edit the file in place. Mark uncertain details as unknown or ask instead of inventing facts.
4. Ensure the pack's `.packwizignore` excludes `/AGENTS.md` so agent guidance does not ship as game content. Preserve existing ignore rules. After changing files inside the pack, run `packwiz refresh` from `packs/<id>/`; never hand-edit `index.toml`.
5. Summarize what was added or changed and list any details that still need confirmation. Do not commit or push.
