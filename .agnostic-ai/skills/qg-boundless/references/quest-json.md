# Boundless questpack, category and quest JSON

Source of truth: Boundless: Quests `1.21.1-neo-12.1` (`quest/QuestData.java`
parses, `quest/QuestTracker.java` evaluates, `client/editor/QuestEditorJsonBuilder.java`
writes). All JSON is read with lenient Gson: unknown keys are ignored, booleans
may be `true` or the string `"true"`, numbers may be strings. The in-game editor
always writes the canonical forms shown here; write them too.

## Where files live

```
<game>/config/boundless/questpacks/<questpack>/      # one folder per questpack
  boundless/pack.json                                # metadata + enabled flag
  pack.png                                           # optional icon (editor list)
  data/<namespace>/quests/
    categories/<category>.json                       # one per tab
    sub-category/<NN>-<sub>.json                     # collapsible groups (list order = file name)
    <category>/<NNN>-<quest>.json                    # quests, any folder depth
```

- For a packwiz pack `<game>` is the pack folder, so the live book is
  `<pack>/config/boundless/questpacks/<questpack>/`. Use the pack id as the
  questpack folder name and namespace unless the user says otherwise.
- The server loads instance questpacks from `config/boundless/questpacks/` and
  syncs them to clients; the mod must be on both sides.
- Also accepted (don't write them): `<questpack>/quests/` or
  `<questpack>/<ns>/quests/` without `data/`; sub-category folders named
  `subcategories/`, `sub_category/`, `subcategory/`; datapacks / mod jars at
  `data/<ns>/quests/` (that is how the built-in pack ships).
- `example.json` and `_example.json` anywhere are ignored.
- Folders starting with `.` or ending `.upload`/`.tmp`/`.temp` are not packs.
- Runtime folders **not to ship**: `config/boundless/backups/`, `quest_state/`,
  `pins/`, `exports/`. The editor also copies the built-in pack to
  `config/boundless/questpacks/boundless/` when opened; ship that only on purpose.
- Images for quest `media` live in `config/boundless/media/` (png/gif), emoji in
  `config/boundless/emoji/`.

### `boundless/pack.json`

```json
{
  "pack": { "pack_format": 0, "description": "Pack B quest book" },
  "boundless": { "enabled": true }
}
```

`enabled: false` hides the questpack unless the server forces it on with
`appliedQuestPacks` in `config/boundless-common.toml` (and `disabledQuestPacks`
forces one off). A legacy `pack.mcmeta` with the same `boundless` block is read
when `pack.json` is missing. The editor may add `boundless.icon_path`.

### The built-in vanilla questpack

Boundless ships 25 vanilla quests (category `minecraft`, IDs like
`getting_started`, `iron_age`, `the_nether`) that show alongside yours. For a
modpack book, ship `config/boundless-common.toml` with
`[UI] enableBuiltinQuestPack = false` (or keep it on deliberately). Quest IDs
are global: reusing one of its IDs replaces that quest.

## Category — `quests/categories/<file>.json`

```json
{
  "id": "create",
  "name": "/oCreate",
  "icon": "create:cogwheel",
  "order": 10,
  "dependency": "",
  "auto_complete": false,
  "layout": "list",
  "exclude_from_all": false,
  "background": "",
  "background_tile_scale": 0.5,
  "background_darkening": false,
  "background_darkening_opacity": 0.45
}
```

| Key | Default | Meaning |
|-----|---------|---------|
| `id` | **required** | Category id quests point at. A file without `id` is skipped. `all` is reserved (the built-in All tab). |
| `name` | id | Tab title; style codes allowed. |
| `icon` | `minecraft:book` | Item id (or a texture path containing `textures/`). |
| `order` | 0 | Tab order, ascending; ties sort by name. |
| `dependency` | none | A quest id: the tab stays locked until that quest is **claimed**. Never point it at a quest inside the same category (deadlock). Unknown id = never locked. |
| `auto_complete` | false | Every quest in the tab claims its rewards automatically. |
| `layout` | list | `"tree"` shows a pannable node graph using each quest's `tree_x/tree_y`. |
| `exclude_from_all` | false | Keep these quests out of the All tab. |
| `background`, `background_tile_scale` (0.1–2), `background_darkening`, `background_darkening_opacity` (0–1) | | Tab background texture and dimming. |
| `stickers` | [] | `[{"type": "icon"|"text", "value": ..., "x", "y", "scale"}]` tree decorations; editor-managed. |
| `reward_profile` | `mixed` | **Plan metadata, ignored by the game** (like `status`). `materials` says the tab pays materials, ammo or food by design, so `validate.py` reports a low capability-reward share as a note instead of a warning. |
| `translations` | | `{"de_de": {"name": "..."}}` |

## Sub-category — `quests/sub-category/<NN>-<file>.json`

```json
{ "id": "basics", "category": "create", "name": "Basics", "icon": "create:andesite_alloy", "order": 0, "default_open": true }
```

- Collapsible group headers inside a list tab. A quest joins one with
  `"sub-category": "<id>"`.
- Groups are listed in **file-name order** (the `order` field is stored but the
  12.1 list sorts by source file name), so prefix file names zero-padded
  (`01-`, `02-`, ... `10-`; an unpadded `10-` sorts before `2-`) and keep
  `order` consistent with them. `validate.py` warns when the file order and
  `order` disagree, and when prefixes have different widths.
- `category` blank = applies to that sub-category id in every category.
- A quest naming a sub-category with no file still works: a header is
  auto-created with the prettified id and the category icon.
- Quests without a sub-category are listed first, above all groups.

## Quest — `quests/<category>/<NNN>-<file>.json`

```json
{
  "id": "andesite_alloy",
  "name": "Andesite Alloy",
  "icon": "create:andesite_alloy",
  "description": "Andesite alloy is the backbone of early /oCreate/x. Mix andesite with iron nuggets...",
  "category": "create",
  "sub-category": "basics",
  "dependencies": ["wrench"],
  "optional": false,
  "repeatable": false,
  "auto_complete": false,
  "hiddenUnderDependency": false,
  "lock_after_dependency": false,
  "completion": {
    "complete": [
      { "collect": "create:andesite_alloy", "count": 16 }
    ]
  },
  "reward": {
    "items": [ { "item": "create:shaft", "count": 16 }, { "item": "create:cogwheel", "count": 8 } ],
    "exp": "points",
    "count": 100
  }
}
```

| Key | Default | Meaning |
|-----|---------|---------|
| `id` | file name | Global quest id (across every questpack and the built-in one). Use `[a-z0-9_]`: `/boundless complete <id>` needs quotes otherwise. Never `all`. |
| `name` | id | Title (editor requires it). Style codes allowed. |
| `icon` | `boundless:quest_book` | Item id or texture path. |
| `description` | "" | Body text; see "Text" below. |
| `category` | `misc` | **Set it.** Without a matching category file the quest only appears under All. |
| `sub-category` | none | Group id (`sub_category`, `subCategory` also read). |
| `dependencies` | [] | One quest id string, or a list. **All** must be *claimed* (redeemed) before this quest can complete. An unknown id locks the quest forever. |
| `incompatible_dependencies` | [] | Mutually exclusive quests: claiming this quest locks every quest listed here (they fail `dependenciesMet`), and a listed quest that is also in `dependencies` must stay *un*completed. Use on both sides of a "choose one path" fork. |
| `lock_after_dependency` | false | Shortcut: treat every dependency as incompatible ("available only until X is done"). |
| `optional` | false | Player may reject it (when `enableQuestRejecting`). Never make a required quest depend on an optional one. |
| `repeatable` | false | After claiming, the player can restart it. Claiming once still satisfies dependents. |
| `auto_complete` | false | Rewards are claimed automatically on completion (also per category / global `autoClaimQuestRewards`). |
| `hiddenUnderDependency` | false | Hide the quest until its dependencies are claimed (the editor writes this camelCase key; `hidden_under_dependency` is also read). |
| `type` | `collection` | `"submission"` (or `"submit"`) makes every `collect` target consumed on claim. Prefer per-target `submit` instead. |
| `completion` | none | `{"complete": [ ...targets ]}` — see objectives.md. No targets = completes as soon as dependencies are met. |
| `reward` | none | See rewards.md. |
| `media` | "" | Image/GIF path relative to `config/boundless/media/`, shown in the details panel. |
| `translations` | | `{"de_de": {"name": "...", "description": "..."}}` |
| `tree_x`, `tree_y` | -1 | Node **centre** in a `"layout": "tree"` category (pixels; the node is 32 px, drawn from x-16 to x+16; ~48–64 px spacing reads well). -1 = automatic 4-wide grid at 48 px. |
| `tree_background` | square | Node shape: `square`, `rounded_square`, `circle`, `diamond`. |
| `tree_origin` | false | The tree view opens centred on this quest (one per category). |
| `import_warnings` | | Written by the FTB Quests importer; read them, then delete. |

Plan files may also carry `"status"` (`planned` → `written` → `validated` →
`tested`); the mod ignores it.

## Ordering

- Quests are listed by **source path** (`quests/<relative path>`, lower case).
  Name files `010-wrench.json`, `020-andesite_alloy.json`, ... so the list reads
  in progression order and there is room to insert. `validate.py` notes a quest
  listed above its own dependency.
- Category tabs: `order`, then name. Sub-categories: file name.
- In tree categories the order only matters for quests without coordinates.

## Tree view (12.1 `QuestTreeWidget`)

- Nodes sit at their `tree_x`/`tree_y` centre; connectors are routed from each
  quest's `dependencies`. The view opens centred on the `tree_origin` quest
  (pan = -origin) and remembers the player's pan and zoom per category.
- **Sub-categories are not shown** in a tree: the widget never reads them.
  Keep the files anyway (the All tab lists quests, and switching `layout`
  back to `list` restores the groups); label regions with category
  `stickers` instead.
- Stickers share the node coordinates: a `text` sticker draws its text with
  the top-left at (x, y) times `scale`; an `icon` sticker centres a 16 px
  item icon on (x, y).
- `scripts/tree_layout.py <plan dir> [--category id]` lays a category out
  (left-to-right columns by dependency, one labelled band per sub-category,
  origin on the first entry quest); `--dry-run` reports sizes first, `--keep`
  keeps hand-placed quests.

## Status model (per player)

`INCOMPLETE` → `COMPLETED` (all targets met and dependencies claimed) →
`REDEEMED` (claimed: rewards given, submit targets taken) — or `REJECTED`
(optional quests). Dependencies, category `dependency` locks and
`hiddenUnderDependency` all look at **claimed** quests, so with auto-claim off a
player must press Claim to progress. Non-repeatable claimed quests drop out of
the active list (completed filter shows them).

## Text

- Plain strings; newlines (`\n`) are honoured, long lines wrap (configurable).
- **Style codes are `/` + a letter**, applied anywhere in `name` and
  `description`: `/w` aqua, `/r` red, `/g` green, `/b` blue, `/y` yellow,
  `/o` gold, `/a` gray, `/p` purple, `/l` bold, `/i` italic, `/e` obfuscated,
  `/h` pulsing highlight (toggles), `/x` reset. Prefer these: they work in
  titles, the list and the pinned HUD.
- Descriptions (the details panel) additionally honour vanilla codes written
  with `&` or `§`: `&0`–`&f` colours, `&l` bold, `&o` italic, `&n` underline,
  `&m` strike, `&k` obfuscated, `&r` reset, `&x&R&R&G&G&B&B` hex colour — and
  `:name:` emoji from `config/boundless/emoji/`.
- **Trap:** every `/` before one of those letters is a code. `and/or` turns the
  rest gold, `km/h` starts a highlight, `/boundless reload` turns blue and loses
  the `b`; in descriptions `R&D` and `Q&A` recolour too. Write `and or`,
  `km per hour`, `R and D`, and mention commands without the slash.
  `validate.py` flags `/` and `&` glued to a word.
- Item names in descriptions are plain text (no item-link syntax).

## Commands

| Command | Use |
|---------|-----|
| `/boundless reload` | Reload questpacks from disk and resync players. |
| `/boundless complete <id\|all> [targets]` | Mark complete, no rewards. |
| `/boundless redeem <id\|all> [targets]` | Complete and grant rewards. |
| `/boundless reset <id\|all> [targets]` | Clear progress. |
| `/boundless questpack list\|enable <id>\|disable <id>` | Toggle instance questpacks. |

All need operator permission.
