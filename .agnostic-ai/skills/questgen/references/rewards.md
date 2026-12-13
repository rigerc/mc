# Reward types (Questlog)

Rewards are defined in a quest's `rewards` array. All reward types support:

- `auto_claim` (default `false`) — give the reward automatically on completion
  instead of requiring the "Collect Rewards" click. Use deliberately: collecting
  is a small dopamine loop; auto-claim suits filler XP or purely mechanical
  unlocks (e.g. stage reveal commands).
- `claim_sound` — sound played on claim.
- `name` / `icon` / `translatable` — display overrides (auto-generated names are
  usually fine for items and XP).

Field names below are taken from the mod's code, which is the source of truth.

## `questlog:item`

```json
{ "type": "questlog:item", "item": "create:cogwheel", "count": 8 }
```

- `item`: ID string, or a full item object with components/enchantments.
- `count`: default `1`. Kept stacks respect max stack size at claim time.

**Choose items from the pack's mods first** — ideally from the mod the quest
teaches (see the authoring guide's "Reward sources" section). The example
above is a *pattern*: substitute the actual namespace and items from your
pack's inventory (mod lang files and recipes are where you find them). Use
vanilla IDs only as a documented fallback when a mod's content can't be
found. Never reward junk or filler — every item should be one the player is
glad to receive at that milestone.

Enchanted/premium rewards for late-tier quests:

```json
{ "type": "questlog:item",
  "item": { "id": "minecraft:enchanted_book",
            "components": { "minecraft:stored_enchantments": { "levels": { "minecraft:fortune": 3 } } } },
  "count": 1 }
```

On 1.20.1 the equivalent uses NBT keys instead of components.

## `questlog:experience`

```json
{ "type": "questlog:experience", "experience": 100, "levels": false }
```

- `experience`: amount (points).
- `levels`: `true` to grant **levels** instead of points. (Field is `levels`,
  not `level`.)

Typical ladder: 25–100 points for short quests, 100–500 mid, levels for major
milestones.

## `questlog:loot_table`

```json
{ "type": "questlog:loot_table", "loot_table": "minecraft:chests/simple_dungeon" }
```

- `loot_table`: ID of a vanilla/modded/datapack loot table. Missing tables only
  log an error — verify the ID.
- Roll context: player is the killer entity and origin is the player's position,
  so tables using `this_entity`/killer/position behave as if the player looted.

### Pairing with a custom datapack loot table

The reward only points at a table; the table itself lives in a datapack
alongside your quest files. Write it like any vanilla loot table:

- **Location:** `data/<namespace>/loot_table/<path>.json` on 1.21+ (folder is
  `loot_table`, singular). On 1.20.1 it is `data/<namespace>/loot_tables/<path>.json`
  — if you support both versions in one pack, ship both paths.
- **Reward ID:** `questlog:loot_table` references the table as
  `<namespace>:<path>`, e.g. `data/mypack/loot_table/quests/crate.json`
  → `"loot_table": "mypack:quests/crate"`.
- A chest-style skeleton works well for quest crates:
  ```json
  {
    "type": "minecraft:chest",
    "pools": [
      {
        "rolls": 1,
        "entries": [
          { "type": "minecraft:item", "weight": 10, "name": "minecraft:iron_ingot", "functions": [{ "function": "minecraft:set_count", "count": { "min": 2, "max": 8 } }] },
          { "type": "minecraft:item", "weight": 3,  "name": "minecraft:diamond" },
          { "type": "minecraft:empty", "weight": 1 }
        ]
      }
    ]
  }
  ```
  (On 1.20.1+, `rolls`/`entries` accept objects with `type: minecraft:uniform`
  etc. if you need ranged rolls; the plain-number form is fine for quest crates.)
- The roll context (player = killer entity and origin) means condition types
  like `minecraft:killed_by_player` pass, and functions such as
  `minecraft:set_potion` or `minecraft:enchant_randomly` work normally.
- Verify the ID before shipping: a missing table only logs an error and pays
  out nothing. Test with `/loot give @s loot mypack:quests/crate` — if that
  fails, the quest reward will fail too.
- Decide whether randomness belongs in the **table** (loot-table pool weights,
  full vanilla condition toolset) or in the **reward** (`questlog:random`,
  visible roll result saved per quest). Use loot tables when you need vanilla
  condition/function richness; use `questlog:random` when the odds should be
  simple, documented, and player-visible.

## `questlog:command`

```json
{ "type": "questlog:command", "command": "/give @s minecraft:cookie",
  "permission_level": 2 }
```

- `command`: must start with `/`; executes as the player at their position.
- `permission_level`: default `2`. The player doesn't need that permission.

Use rarely. Prefer a real reward type when one exists; when you do use
commands, prefer selectors scoped to the claiming player (`@s`). Command
rewards are the one place where vanilla/global items (e.g. `/give @a` for a
server-wide event) can make sense — but the reward source hierarchy still
applies to what you give.

## `questlog:choice`

Player picks `pick_count` rewards from the list (default 1):

```json
{ "type": "questlog:choice", "pick_count": 1,
  "choices": [
    { "type": "questlog:item", "item": "minecraft:diamond", "count": 2 },
    { "type": "questlog:item", "item": "minecraft:emerald", "count": 5 },
    { "type": "questlog:experience", "experience": 100 }
  ] }
```

Choices are displayed indented under the choice entry. Every option should be
**genuinely tempting and from the relevant mod** — a choice between two
worthwhile things, not between diamonds and a stick. Keep choices roughly
equal in value; label non-obvious options with `name`.

## `questlog:random` (weighted pool)

Rolls `roll_count` times on claim; rolls are independent (duplicates possible).
The roll result is saved and persists across restarts.

```json
{ "type": "questlog:random", "roll_count": 1, "empty_weight": 0,
  "entries": [
    { "weight": 10.0, "reward": { "type": "questlog:item", "item": "create:shaft", "count": 8 } },
    { "weight": 5.0, "reward": { "type": "questlog:item", "item": "create:cogwheel", "count": 4 } },
    { "weight": 1.0, "reward": { "type": "questlog:item", "item": "create:brass_ingot", "count": 3 } }
  ] }
```

- `entries`: `{ "weight": number, "reward": <Reward> }`; weight default `1`.
- `empty_weight`: weight of rolling **nothing**, default `0`.
- `roll_count`: default `1`.

The example above is a worked pattern — a pool themed around **one mod's item
spread**, common components cheap, the premium tier rare. Theme pools by mod
or progression stage, never "random junk bag"; the rare tier should be the
item players *hope* to hit (premium mod item, high enchant), not common
materials.

**Weight math** (chance = entry weight ÷ total weight, total includes
`empty_weight`): entries with weights 10, 10, 5, 1 and empty 0 → total 26, so
the rare item is 1/26 ≈ 3.8%. Put this math in a comment of your pack notes or
the quest description when odds matter — never as a JSON comment (JSON has none).

Pool design rules (see authoring-guide.md for the rationale):

- Pool contents must be relevant to the quest that grants them (theme by mod or
  progression stage, not "random loot bag").
- Keep `empty_weight: 0` unless disappointment is intentional; an entry whose
  weight equals the empty weight pays out only 50% of the time.
- Match weights to value: common items high, jackpot items low. Use tiers
  (common / uncommon / rare / epic) consistently across the pack.
- Where fairness matters, prefer `choice` — it avoids the "my random roll was
  useless" frustration.
- Every table should draw exactly what you intend; `roll_count > 1` with
  duplicates can double-give jackpot items — usually keep it `1`.
