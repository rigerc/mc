# Quest JSON schema (Questlog)

Quests live at `<config>/questlog/quests/*.json`. The file path (without
`.json`) is the quest ID: `quests/getting_started/welcome.json` →
`questlog:getting_started/welcome`. Subfolders are fine. Namespace is always
`questlog:` because definitions are loaded from the config directory.

Full example of a typical quest:

```json
{
  "title": "Harvest 64 Wheat or Slay 10 Creepers",
  "description": "Two paths, one goal. Pick your style.\n\n[See the next quest!](quest:getting_started/welcome)",
  "description_completed": "Nice work! The farm is yours.",
  "description_failed": "Too slow — try again!",
  "icon": { "item": "minecraft:stone_hoe" },
  "chapter": "main",
  "sort_order": 10,
  "hidden": false,
  "hide_when_completed": false,
  "include_in_main": false,
  "repeatable": false,
  "global": false,
  "translatable": false,
  "prerequisites": [
    {
      "type": "questlog:quest_complete",
      "quest": "questlog:getting_started/welcome",
      "name": "Complete Welcome Quest"
    }
  ],
  "objectives": [
    { "type": "questlog:item_obtain", "item": "minecraft:wheat", "required_amount": 64, "name": "Harvest 64 Wheat" }
  ],
  "failures": [],
  "rewards": [
    { "type": "questlog:item", "item": "minecraft:cake", "count": 1 }
  ],
  "toast_on_unlock": true,
  "toast_on_complete": true,
  "show_popup_on_unlock": false,
  "completed_sound": null,
  "triggered_sound": null
}
```

## Core fields

| Field | Type | Default | Meaning |
|-------|------|---------|---------|
| `title` | string | — (required) | Quest title. |
| `description` | string / JSON text component | `""` | Shown in the quest page. Supports inline rich text (below). |
| `description_completed` | string/component | — | Replaces the description once completed. |
| `description_failed` | string/component | — | Replaces the description once failed. |
| `icon` | string item ID or Renderable object | — | Rendered in the list. `"minecraft:diamond"` or `{"item": "…"}` or `{"texture": "ns:path.png"}`. |
| `prerequisites` | Objective[] | `[]` | All must complete for the quest to **trigger** (appear + start tracking). Alias: `requirements`. |
| `objectives` | Objective[] | `[]` | All must complete for the quest to complete. **Empty = completes instantly** — only do this deliberately (lore quests). |
| `failures` | Objective[] | `[]` | Any completed failure condition fails the quest (stops tracking; needs reset). |
| `rewards` | Reward[] | `[]` | Claimed manually unless `auto_claim`. |
| `chapter` | string | `"questlog:main"` | Chapter file path this quest belongs to. |
| `include_in_main` | boolean | auto (`true` if chapter is main) | Also show in the main chapter. |
| `sort_order` | integer | `0` | List order (ascending). Ties break alphabetically by title, then ID. |
| `hidden` | boolean | `false` | Hide entirely (e.g. secret quests; can still be referenced). |
| `hide_when_completed` | boolean | `false` | Hide once done (stays until rewards collected). |
| `repeatable` | boolean | `false` | Repeatable quest. |
| `global` | boolean | `false` | Shared-progress quest (per player normally). |
| `translatable` | boolean | `false` | Treat `title`/`description`/custom button texts as translation keys. |

## Trigger / completion semantics (important)

- A quest with **no prerequisites is available immediately** and starts tracking.
- Objectives don't accumulate progress until the quest is **triggered**
  (prerequisites all complete). Exceptions: prerequisites themselves always
  track, and `stat` with `retroactive: true` reads the player's total.
- Quest is completed when **all** top-level objectives are complete (nest
  `or` logic for "any of"). It is failed when **any** failure condition
  completes — failed quests stop tracking until reset via
  `/ql progress reset`.

## Repeatable & global quests

Two quest-level flags change who does the quest and how often:

### `repeatable: true`

- Once the quest is completed **and** all rewards collected, the quest page
  gains a **"Reset Quest"** button. Resetting zeroes all objectives,
  un-triggers prerequisites, and revokes rewards — the player can then do the
  quest again and claim again.
- A repeatable quest is meant to be *re-done by the same player*: dailies,
  resource turn-ins, practice fights. Chain requirements still gate the first
  trigger; each reset re-arms the whole chain's state for this quest only
  (a `quest_complete` prerequisite of *another* quest stays completed).
- Design notes: make repeatable quests cheap to redo (short objectives,
  modest rewards scaled to the repeat cost) and don't make progression gates
  repeatable — a quest that unlocks a chapter shouldn't be resettable.
- `/ql progress reset` works on any quest regardless of this flag; the button
  is the repeatable-only path.

### `global: true`

- Global quests use **one shared instance** for the whole server. Progress is
  stored in world data (`global_quests.questlog.dat`), not per-player: when a
  quest's state updates, it is saved and re-synced to every online player.
- Practical consequences:
  - Objective progress and completion are **shared** — the server-wide
    community-goal pattern ("we kill 500 zombies together").
  - **Reward claiming is shared too.** Whoever clicks "Collect" receives the
    payout; afterwards the reward shows as collected for everyone. Design the
    payout for a single recipient: either accept it, use `auto_claim` (pays the
    player who completed the last objective), or pay everyone deliberately via
    a `questlog:command` reward (e.g. `/give @a …`) instead of item rewards.
  - A `repeatable` + `global` quest resets **for everyone**.
- Don't make normal progression quests global; reserve it for server events,
  community goals, and boss-summons style content. Note progress is
  poll-able by anyone — secrets shouldn't be global.

## Notification options

- `toast_on_unlock` (default `true`) — toast when the quest becomes available.
- `toast_on_complete` (default `true`) — toast on completion.
- `show_popup_on_unlock` (default `false`) — popup on unlock.
- `badge` — custom inventory-button badge texture for this quest:
  `{ "texture": "ns:path.png", "u": 0, "v": 0, "width": 16, "height": 16,
  "texture_width": 256, "texture_height": 256, "frames": 4, "frame_time": 150 }`.
  Animated badges use a **vertical** spritesheet (`frames > 1`).

## Text & sound options

- `completed_sound`, `triggered_sound` — sound event IDs.
- Button text overrides (literal unless `translatable`): `back_button_text`,
  `collect_button_text`, `uncollected_text`, `collected_text`.

## UI customization (per-quest)

```jsonc
"background_texture":   "questlog:textures/gui/quest_page.png",  // main panel
"right_panel_texture":  "…",       // 9-sliced; defaults to background
"peripheral_texture":   "…",       // buttons/dividers/toasts
"overlay": "ns:path.png",          // drawn over the main panel
"overlay_width": 275, "overlay_height": 166,
"overlay_x_offset": 0, "overlay_y_offset": 0,
"left_panel_width": 275, "right_panel_width": 170, "panel_height": 166,
"left_panel_x_offset": 0, "left_panel_y_offset": 0,
"right_panel_x_offset": 0, "right_panel_y_offset": 0,
"disable_details_button": false,   // lock the details panel
"details_open_by_default": false,
// palette colors, "#RRGGBB"
"text_color": "#4C381B", "completed_text_color": "#529E52",
"hovered_text_color": "#FFFFFF", "title_color": "#4C381B",
"progress_text_color": "#9E7852"
```

Use these sparingly — themed quest pages for bosses/lore moments, not defaults.
Don't hard-code pixel offsets you haven't seen rendered; prefer defaults.

## Description rich text

The string `description` supports a Markdown-ish link syntax:

- **Quest link** — `[Display text](quest:quest_id)` — clickable, jumps to that
  quest. IDs are namespaced paths (`questlog:chapter1/step_2`), and the link
  form drops the `questlog:` prefix: `[Next!](quest:chapter1/step_2)`.
- **Hover image** — `[Hover text](image:ns:path.png)` or with explicit size
  `[text](image:ns:path.png:width:height)` or animated
  `[text](image:ns:path.png:width:height:frames:frame_time)`
  (vertical spritesheet, `frame_time` in ms).
- A `description` can also be a raw JSON text component (object or array) for
  full control (colors, hover events).

Write flowing prose with `\n` paragraphs — avoid manual alignment breaks.

## Objective / Reward display fields

Every objective and reward object accepts display fields on top of its own:

- `name` — shown in the UI. If omitted, one is auto-generated from the type and
  target (`Obtain Diamond`, `Mine Stone`…). Write `name` when the auto name is
  awkward (tags, components, multi-target logic groups).
- `icon` — Renderable (item ID string or `{"item": …}` / `{"texture": …}`).
- `translatable` — treat `name` as a translation key.
- Rewards additionally: `claim_sound`, `auto_claim` (claim without clicking).

For logic groups (`and`/`or`), set a `name` on the group and on each child.

## Chapter JSON schema

`<config>/questlog/chapters/*.json`. File name is the chapter ID
(`main.json` → `questlog:main`). The `main.json` chapter is auto-created with
`default_chapter: true` if missing — keep it as the default unless you have a
reason.

```jsonc
{
  "name": "Getting Started",            // or translation key if translatable
  "translatable": false,
  "icon": { "item": "minecraft:knowledge_book" },   // Renderable
  "order": 0,             // tab order; lower first; ties break by ID
  "default_chapter": false,  // treated as the main chapter
  "hidden": false,           // hide the tab entirely
  "hide_when_empty": false   // show only when it has ≥1 visible quest
}
```

Chapters with no visible quests still occupy a tab; use `hide_when_empty: true`
for late-game or optional chapters so early players see a clean book.

## Broken-file behavior

If a quest JSON fails to parse, Questlog keeps it in the book as
"Broken Quest (<id>)" with the error message as the description and the
`chapter` regex-extracted from raw text. When you see that, fix the JSON —
don't just re-save it.
