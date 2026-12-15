# Boundless objectives (completion targets)

A quest's objectives are the `completion.complete` list. **Every** target must
be satisfied (AND); a quest with no targets completes as soon as its
dependencies are claimed. One target object = one objective; its kind is the
first recognised key, checked in this order: `collect`, `submit`, `kill`,
`achieve`/`advancement`, `effect`, `observe`, `check`, `biome`, `dimension`,
`xp`, `levelup_level`, `field`. An object with none of these keys is silently
dropped. A non-numeric `count` makes the whole quest fail to load.

```json
"completion": {
  "complete": [
    { "collect": "create:andesite_alloy", "count": 16 },
    { "kill": "minecraft:zombie", "acceptedMobs": ["minecraft:zombie", "minecraft:husk"], "count": 10 }
  ]
}
```

## Kinds

| Kind | JSON | Completes when | Notes |
|------|------|----------------|-------|
| Collect | `{"collect": "<item>", "count": N}` | the player has held N at once | Progress is **remembered** (the best count ever seen), items are **not** taken. Accepts `#tag` (item tag, falls back to block tag) and components: `"minecraft:potion{potion_contents:{potion:\"minecraft:swiftness\"}}"` or `[...]` syntax. |
| Submit | `{"submit": "<item>", "count": N}` | N are in the inventory when claiming | The items are **taken** on claim. Same ID/tag/component syntax. |
| Kill | `{"kill": "<entity>", "count": N}` | the player killed N | Counted per exact entity ID since the counter started; **no entity tags**. |
| Advancement | `{"achieve": "<advancement>"}` | the advancement is done | The editor writes `achieve`; `advancement` is also read. Great for "enter the Nether" style milestones (`minecraft:nether/root`). |
| Effect | `{"effect": "<mob_effect>"}` | the effect was active once | Remembered after first detection. |
| Observe | `{"observe": "<entity, block or item>"}` | the player looked at one within 24 blocks | Entity IDs first, then blocks, then items (dropped items / item frames). |
| Biome | `{"biome": "<biome>"}` | the player stood in it once | Exact ID, no biome tags. |
| Dimension | `{"dimension": "<dimension>"}` | the player was in it once | `minecraft:the_nether`, `minecraft:the_end`, modded IDs. |
| Check | `{"check": "Button text"}` | the player ticks it in the book | Read/acknowledge quests ("I understand"). `true` or empty = "Understand". |
| XP | `{"xp": "points"\|"levels", "count": N}` | the player has N points / levels | **Spent** on claim. Anything other than `levels` means points. |
| LevelUp level | `{"levelup_level": N}` | LevelUp mod level ≥ N | Needs the `levelup` mod; never completes without it. |
| Text field | `{"field": "answer", "field_text": "hint"}` | the player types the answer | Case-insensitive, trimmed. Riddles, passwords from lore. |

### Alternatives in one objective

`collect`, `submit` and `kill` take an `acceptedItems` / `acceptedMobs` list:
counts of all listed IDs are **summed** ("16 of any log", "10 zombies or
husks"). The single key holds the first entry (the editor writes both).

```json
{ "collect": "minecraft:oak_log", "acceptedItems": ["minecraft:oak_log", "minecraft:birch_log"], "count": 16 }
```

For tags prefer `"collect": "#minecraft:logs"`.

There is no OR between different objective kinds and no negation: split the
alternatives into separate optional quests, or use `incompatible_dependencies`
for "pick one path" forks.

## Quest type `submission`

`"type": "submission"` on the quest turns every `collect` target into a
`submit` (taken on claim). Prefer explicit `submit` targets so the intent is
visible per objective.

## Choosing kinds (design)

- Teach a mod with `collect` of its key item (detect, don't take).
- Use `submit` only when the cost *is* the point (a turn-in, a sink for
  automation output) and say "handed in" in the description.
- Milestones like "reach the Nether" are `dimension` or `achieve`
  (`minecraft:story/enter_the_nether`), not an empty quest.
- `observe` suits "find this structure block / creature" exploration.
- `check` quests are for lore, warnings and pack rules; keep them few.
- `kill` counts are global per entity type for the player, so "kill 10
  zombies" can already be done when the quest appears.

## Legacy formats (read, but don't write)

`completion` as an array (`[{"item": ..., "count": ...}, {"entity": ...}]`),
`{"targets": [...]}`, or one bare target object are still parsed with the older
keys (`item`, `entity`). The editor rewrites them to `complete[]` on save;
`validate.py` notes them.
