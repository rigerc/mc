# Objective types (Questlog)

Objectives appear in three roles: `prerequisites` (all must complete to trigger
the quest), `objectives` (all must complete to finish it), and `failures` (any
one failing condition fails the quest). Each objective is a JSON object with a
`type` (the `questlog:` prefix is optional — `"item_obtain"` works).

All types support:

- `required_amount` (default `1`) — units of progress needed.
- Display fields: `name`, `icon`, `translatable` (see quest-json.md).

`entity`, `block`, `item`, `biome`, and `structure` IDs accept **tags** with a
`#` prefix (e.g. `"item": "#minecraft:logs"`). Dimensions and effects do not
support tags yet.

## Items

| Type | Tracks | Extra fields |
|------|--------|--------------|
| `questlog:item_obtain` | Items obtained by any means | `item`, `components` |
| `questlog:item_craft` | Items crafted **or smelted** | `item`, `components` |
| `questlog:item_use` | Items used (right-click) | `item`, `components` |
| `questlog:item_drop` | Items dropped | `item`, `components` |
| `questlog:item_equip` | Items equipped | `item`, `slot`, `components` |

- `slot`: `mainhand`, `offhand`, `head`, `chest`, `legs`, `feet`; omit for any.
- `components`: data-component predicate the item must match, e.g.
  `"components": { "minecraft:custom_name": "'Magic Feather'" }`.
  These are 1.21 data components (not NBT).
- `item` may also be an object `{"id": "minecraft:feather", "components": {…}}`.

```json
{ "type": "questlog:item_obtain", "item": "minecraft:feather",
  "components": { "minecraft:custom_name": "'Magic Feather'" },
  "required_amount": 1, "name": "Find the Magic Feather" }
```

## Blocks

| Type | Tracks | Extra fields |
|------|--------|--------------|
| `questlog:block_mine` | Blocks broken | `block` |
| `questlog:block_place` | Blocks placed | `block` |
| `questlog:block_interact` | Right-clicks on a block | `block`, `item` (held item required, optional) |
| `questlog:trample` | Farmland trampled (works with modded `FarmBlock` subclasses) | `block` |

## Entities

| Type | Tracks | Extra fields |
|------|--------|--------------|
| `questlog:entity_kill` | Kills of an entity type | `entity` |
| `questlog:entity_death` | Deaths **to** an entity type | `entity` |
| `questlog:entity_tame` | Tames | `entity` |
| `questlog:entity_breed` | Breedings | `entity` |
| `questlog:entity_approach` | Getting within range | `entity`, `range` (default 5), `custom_name` |

`entity_approach` may target a named entity:

```json
{ "type": "questlog:entity_approach", "entity": "minecraft:villager",
  "custom_name": "Elder Villager", "range": 5 }
```

## Travel & discovery

| Type | Tracks | Extra fields |
|------|--------|--------------|
| `questlog:visit_biome` | Entering a biome (tag-capable) | `biome` |
| `questlog:visit_dimension` | Entering a dimension (no tags) | `dimension` |
| `questlog:visit_structure` | Being inside a structure (tag-capable) | `structure` |
| `questlog:visit_position` | Entering an axis-aligned box | `bounds` |

`bounds` fields are all optional (default to world extrema):
`minX/maxX`, `minY/maxY`, `minZ/maxZ`.

```json
{ "type": "questlog:visit_position", "name": "Find the secret coordinates",
  "bounds": { "minX": 100, "maxX": 110, "minY": 64, "maxY": 70, "minZ": 100, "maxZ": 110 } }
```

## Progression triggers

| Type | Tracks | Extra fields |
|------|--------|--------------|
| `questlog:advancement` | Granting a vanilla/modded advancement | `advancement` (e.g. `minecraft:story/mine_diamond`) |
| `questlog:quest_complete` | Completion of another quest — **the standard prerequisite** | `quest` (full quest ID, e.g. `questlog:getting_started/welcome`) |
| `questlog:origin` | Player has an Origins origin (requires Origins installed) | `origin` (e.g. `origins:avian`) |
| `questlog:effect_added` | Gaining a status effect | `effect` |
| `questlog:enchant` | Enchanting events | `enchantment`, `level` (default 1), `item` — all optional, **additive** predicates |
| `questlog:stat` | A vanilla statistic value | `stat`, `retroactive` |
| `questlog:read` | Player opens the quest page — useful as an "acknowledge" task | — |
| `questlog:unobtainable` | Nothing (hidden from the list) — for command-driven or lore-only quests | — |

`stat` semantics: with `retroactive: true` (default) progress equals the
player's **total** stat value, including anything earned before the quest
existed. With `retroactive: false` progress counts only the delta **since the
quest started**. Use `false` for budgets and limits (time limits, kill
limits), usually inside `failures`. This is the mod's own time-limit example
(`play_time` counts ticks, so 6000 = 5 minutes):

```json
"failures": [
  { "type": "questlog:stat", "stat": "minecraft:play_time",
    "required_amount": 6000, "retroactive": false,
    "name": "Don't take longer than 5 minutes" }
]
```

**Only custom (general) stats work.** The mod looks `stat` up in the
`minecraft:custom_stat` registry, so per-block/item/entity stats (mined,
crafted, used, killed …) are not available — use `block_mine`,
`item_craft`, `item_use` or `entity_kill` for those. Valid examples:
`minecraft:play_time`, `minecraft:mob_kills`, `minecraft:deaths`,
`minecraft:jump`, `minecraft:damage_taken`, `minecraft:fish_caught`,
`minecraft:animals_bred`, `minecraft:walk_one_cm`, `minecraft:sleep_in_bed`.
Mods can register their own custom stats under their namespace.

## Logic groups

- `questlog:and` — completes when **all** children complete.
- `questlog:or` — completes when **any** child completes.
- `questlog:not` — inverts a single child; field is `objective` (singular).

```json
{
  "type": "questlog:or",
  "name": "Complete either objective",
  "objectives": [
    { "type": "questlog:item_obtain", "item": "minecraft:wheat", "required_amount": 64, "name": "Harvest 64 Wheat" },
    { "type": "questlog:entity_kill", "entity": "minecraft:creeper", "required_amount": 10, "name": "Slay 10 Creepers" }
  ]
}
```

Notes:

- Children are full objective objects and can nest.
- On `and`/`or`, the parent completes as soon as the condition is met; children
  each track independently. Give the group and its children distinct `name`s.
- `not` is mainly for prerequisites: "start this quest if the player has NOT
  done X". A `not` inside `objectives` completes instantly for any player who
  hasn't done the child action — usually not what you want.

## Choosing objectives well

- Prefer objectives the player can see progress toward (`item_obtain`,
  `entity_kill`) over pure flags where a natural task exists.
- `visit_dimension` / `visit_biome` / `visit_structure` make good *tasks*, not
  just end-markers — pair them with a reason in the description.
- For hard gates, `advancement` is cleaner than recreating the condition.
- Use `quest_complete` prerequisites to build chains; avoid long single-file
  quests with 10+ objectives — split into a chain so progress feels earned.
