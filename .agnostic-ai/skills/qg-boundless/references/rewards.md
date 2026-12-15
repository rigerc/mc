# Boundless rewards

A quest has one `reward` object. Everything in it is granted together when the
player claims the quest (or at completion with auto-claim). Items that don't
fit drop at the player's feet.

```json
"reward": {
  "items": [
    { "item": "create:cogwheel", "count": 8 },
    { "item": "create:shaft", "count": 16 }
  ],
  "exp": "points",
  "count": 150,
  "commands": [ { "command": "effect give @s minecraft:speed 120 1", "title": "Speed II (2 min)", "icon": "minecraft:sugar" } ],
  "lootTables": [ { "lootTable": "minecraft:chests/simple_dungeon", "title": "Dungeon chest roll", "icon": "minecraft:chest" } ],
  "advancements": [ "mypack:quests/create_started" ],
  "toasts": [ { "title": "Chapter done", "description": "Create basics complete", "icon": "create:brass_ingot" } ]
}
```

| Key | Form | Effect |
|-----|------|--------|
| `items` | `[{"item": "<id>", "count": N}]` | Gives N of the item. Components allowed: `"minecraft:enchanted_book[stored_enchantments={levels:{\"minecraft:mending\":1}}]"` (or `{...}`); a parse failure gives the plain item. **Tags are not allowed** — a `#tag` reward is skipped. A missing item ID is skipped with a log warning, nothing in the book. |
| `exp` + `count` | `"points"`, `"levels"`, `"levelup"`, `"levelup_levels"` | XP points or levels (`levelup*` need the LevelUp mod). The **top-level `count` is the XP amount**; it does nothing without `exp`. Unknown `exp` values give points. |
| `commands` | `[{"command": "...", "title": "...", "icon": "<item>"}]` or plain strings | Run as the player at **permission level 4**, output suppressed. Leading `/` optional. Give every command a `title` (the book shows it). |
| `functions` | `[{"function": "ns:path", "title", "icon"}]` | Runs `function ns:path` the same way. |
| `lootTables` | `[{"lootTable": "ns:path", "title", "icon"}]` | Rolls the loot table (gift context) once per claim. The editor writes these as a `loot give @s loot ...` command entry instead; both work. |
| `advancements` | `["ns:path"]` | Grants every remaining criterion. |
| `toasts` | `[{"title", "description", "icon"}]` | Pops a toast on claim (cosmetic). |

Single forms also exist (`"item"` + `"count"`, `"command"`, `"lootTable"`,
`"advancement"`, `"toast"`) but collide with the XP `count`: always use the
list forms above.

## Randomness

Boundless has **no weighted random pool and no "choose one" reward**.

- **Per-unit random items:** an item entry with `acceptedItems` rolls each unit
  independently and uniformly:
  `{"item": "minecraft:diamond", "acceptedItems": ["minecraft:diamond", "minecraft:emerald"], "count": 4}`
  gives 4 items, each 50/50 — on average 2 + 2. Repeating an ID does not
  weight it: duplicates are removed when loaded, so every listed item has equal
  odds. Document the odds in the description.
- **Weighted pools:** use `lootTables` with a mod's loot table, or ship your own
  loot table in a datapack the pack loads (KubeJS, or a global-datapack mod).
  Verify it exists (`validate.py` checks the scanned jars).
- **Choice:** model "pick one" as optional sibling quests that are mutually
  `incompatible_dependencies`, each paying one option.

Never gate required progression behind a random outcome.

## Sizing (same rules as any quest book)

- Early quests: the mod's starter items, 3–8, or ~50–100 XP points.
- Mid quests: components and machines in bulk (10–20) or 250–500 points.
- Late quests: premium items, levels; the book's finale gets one unique from
  the flagship mod.
- Draw rewards from the objective's mod (palette.py), keep amounts consistent
  within a category, and run validate.py's reward audit.
- Repeatable quests pay per claim: size rewards to the repeat cost.
- Commands are a last resort (they bypass the audit); prefer items, XP and
  loot tables.
