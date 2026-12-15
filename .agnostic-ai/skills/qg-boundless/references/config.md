# boundless-common.toml

Verified against `net/revilodev/boundless/Config.class` in `boundless-1.21.1-neo-12.1.jar`
(the static initializer that builds the `ModConfigSpec`). It is a NeoForge **COMMON**
config named `boundless-common.toml`, so it lives in the game's `config/` folder; in a
packwiz pack that is `<pack>/config/boundless-common.toml`. Ship only the keys the pack
changes: NeoForge fills in the rest with their defaults on first launch.

Re-check after a Boundless update (the keys moved between releases before):

```bash
unzip -o -q <boundless jar> net/revilodev/boundless/Config.class -d <scratch>
javap -c -p <scratch>/net/revilodev/boundless/Config.class | awk '/static \{\};/,0' | grep -E "String|push|pop"
```

Sections come from `push`/`pop`, and keys from the string before each `define…` call.
The color keys go through a `colorConfig(key, default, what)` helper.

## Top level (no section)

| key | type | default | what it does |
| --- | --- | --- | --- |
| `disabledQuestCategories` | list of strings | `[]` | Quest category IDs to disable completely |
| `appliedQuestPacks` | list of strings | `[]` | Instance questpack IDs the server enables explicitly |
| `disabledQuestPacks` | list of strings | `[]` | Instance questpack IDs the server disables explicitly |

## `[UI]`

| key | type | default | what it does |
| --- | --- | --- | --- |
| `enableBuiltinQuestPack` | bool | `true` | Set `false` to drop the mod's built-in vanilla questpack (25 quests) when the pack ships its own book |
| `pinnedQuestHudPosition` | string | `bottom_left` | `bottom_left`, `bottom_right`, `top_left` or `top_right` |
| `hideQuestBookInInventory` | bool | `false` | Hide the quest-book button in the inventory |
| `questBookInventoryButtonPosition` | string | `beside_recipe_book` | Or `above_offhand_slot` |
| `centerInventoryWithQuestPanel` | bool | `true` | Center the inventory and the quest panel together |
| `hideCategoryHeader` | bool | `false` | Hide the category header bar |
| `filterDisplayMode` | string | `tabs` | `tabs`, `buttons` or `hidden` |
| `disableCategories` | bool | `false` | Turn off category tabs and category filtering |
| `showIdField` | bool | `false` | Editor: show the ID field instead of generating IDs |
| `hideQuestWidgetIcons` | bool | `false` | Hide icons in quest lists |
| `questTextScale` | double 0.5–1.0 | `1.0` | Scale of list titles and detail text |
| `questIconScale` | double 0.5–1.0 | `1.0` | Scale of list and detail icons |
| `enableQuestSearchBox` | bool | `false` | Show a search box above the quest list (worth turning on for a big book) |
| `expandTreeToggle` | bool | `true` | Expand-panel button on tree views |
| `customBackgrounds` | bool | `true` | Draw category backgrounds |
| `enableBackgroundThemes` | bool | `true` | Allow category background themes on this client |
| `stickyDescriptionHeaders` | bool | `true` | Keep the detail header fixed above the description |
| `enableDescriptionColors` | bool | `true` | Render `/`-style color codes in descriptions |
| `questWidgetTextColor` | hex string | `FFFFFF` | Quest titles in lists |
| `descriptionTextColor` | hex string | `CFCFCF` | Description text without an inline color |
| `descriptionTitleColor` | hex string | `FFFFFF` | Description titles |
| `requiresTextColor` | hex string | `FF9F0F` | Requirement headings |
| `submitTextColor` | hex string | `1D9633` | Submit and input headings |
| `collectTextColor` | hex string | `1D9633` | Collect headings |
| `killTextColor` | hex string | `FF5555` | Kill headings |
| `effectTextColor` | hex string | `55FFFF` | Effect headings |
| `achieveTextColor` | hex string | `55FFFF` | Advancement headings |
| `observeTextColor` | hex string | `B46CFF` | Observation headings |
| `biomeTextColor` | hex string | `55CC55` | Biome headings |
| `dimensionTextColor` | hex string | `FF5555` | Dimension headings |
| `rewardTextColor` | hex string | `A8FFA8` | Reward headings and entries |
| `completedTextColor` | hex string | `55FF55` | Completed objective text |
| `incompleteTextColor` | hex string | `FF5555` | Incomplete and invalid objective text |
| `unlockTextColor` | hex string | `FFD700` | Category unlock text |
| `enableDescriptionReadMore` | bool | `true` | Collapse long descriptions behind "read more" |
| `enableDescriptionTextWrapping` | bool | `true` | Wrap descriptions to the panel width |
| `descriptionTextAlignment` | string | `left` | `left`, `center`, `right` or `adjust` |
| `enableQuestToasts` | bool | `true` | Toasts when a quest unlocks |

## `[Functionality]`

| key | type | default | what it does |
| --- | --- | --- | --- |
| `disableQuestPinning` | bool | `false` | Turn off pinning and the pinned-quest HUD |
| `autoClaimQuestRewards` | bool | `false` | Claim rewards automatically on completion |
| `enableQuestRejecting` | bool | `true` | Let players reject optional quests |
| `enableQuestScrolls` | bool | `true` | Allow quest completion scrolls |
| `quickEdit` | bool | `false` | Operators can open a quest in the editor from its book page |
| `multiLanguageQuests` | bool | `true` | Use the translation that matches the client's language when available |
| `preferredLanguage` | string | `client` | Translation language, or `client` to follow the client |
| `questPackBackupInterval` | string | `5m` | `1m`, `5m`, `10m`, `30m` or `off` (backups go to `config/boundless/backups`, which never ships) |

## `[Gameplay]`

| key | type | default | what it does |
| --- | --- | --- | --- |
| `disableQuestBook` | bool | `false` | Turn off the quest-book item and keybind, but keep the inventory panel |
| `spawnWithQuestBook` | bool | `false` | Give new players the quest book |

## `[Development]`

Diagnostics only. Never ship `devMode = true`.

| key | type | default |
| --- | --- | --- |
| `devMode` | bool | `false` |
| `debugQuestLoading` | bool | `true` (only while devMode is on) |
| `debugUiPerformance` | bool | `true` (only while devMode is on) |
| `debugNetworkTransfers` | bool | `true` (only while devMode is on) |

## Typical pack file

```toml
[UI]
	#The pack ships its own book, so the built-in vanilla questpack stays off.
	enableBuiltinQuestPack = false
	enableQuestSearchBox = true

[Gameplay]
	spawnWithQuestBook = true
```

`discover status` reports the `enableBuiltinQuestPack` setting. `validate` flags
unknown keys and keys placed in the wrong section (see `KNOWN_CONFIG` in `validate.py`).
