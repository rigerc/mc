# Questbook authoring guide (Boundless: Quests)

Design guidance distilled from community quest-book experience (GTNH, FTB, ATM,
Cobblemon, Crimson Arcana post-mortems), mapped onto Boundless. Boundless books
are tabs (categories) holding either a **list** (optionally grouped into
collapsible sub-categories) or a **tree** (nodes at `tree_x`/`tree_y` with
dependency lines). Quests unlock through `dependencies` on other quests'
*claims*.

## 1. Planning the progression

- Outline the route before writing: list mods, mark main-path vs optional,
  define stages (early: hand tools, limited ores, starter food; mid: machines
  or magic, nether travel, automation; late: high-tier power, bosses).
- Each mod's own advancement tree is a good guide to its intended order:
  `discover.py adv <graph> <ns>` prints it with the tier of each step's
  items (or of its icon, for custom triggers such as Create's `*_builtin`).
  Steps the tree puts late but the recipe graph tiers low are candidates for
  an earlier quest. A long chain of only children (`> ` lines) is a natural
  quest chain. `[goal]`/`[challenge]` frames are milestones or optional
  extras. `hidden` advancements are secrets: don't spoil them in main-path
  quests.
- Wherever a player needs outside knowledge, plan a quest that explains it —
  the quest book substitutes for a wiki.
- Decide pacing across mods: finish one mod before the next, or reach a
  milestone and return. Either is fine; be consistent and signpost the return.

## 2. Categories and structure

- One category per mod or per progression stage; `order` sets the tab order.
  Turn off the built-in vanilla questpack (`enableBuiltinQuestPack = false`)
  when the pack ships its own starter category, or its 25 vanilla quests sit
  beside yours.
- **List or tree.** Lists suit linear tutorials and big mods split into
  sub-categories (Basics / Automation / Late game). Trees suit branching
  progressions where seeing the shape matters; give every quest `tree_x`/
  `tree_y` (multiples of ~48 px), one `tree_origin`, and lay the spine
  left-to-right or top-to-bottom. `scripts/tree_layout.py` does this from the
  dependency graph (and turns sub-categories into labelled bands, since a
  tree does not show them); check the result in the `render_book.py` map
  before promoting. Hub quests with many direct dependents still fan out:
  if a tree looks like a broom, chain some of those quests instead.
- **Visible entries.** Each category needs at least one quest with no
  dependencies, and the tab should not be `dependency`-locked behind content
  the player has no reason to do first. Parallel entry quests are fine.
- **Reading order is the file name.** The list shows quests in source-path
  order, so number files (`010-`, `020-`, ... leaving gaps) along the spine,
  with side quests numbered right after the milestone they branch from.
  Sub-category headers are also ordered by file name, zero-padded
  (`01-basics.json`, so `10-` sorts after `09-`).
- **Spine and branches.** Put quests that introduce a mod's big feature on the
  spine; optional side quests (`"optional": true`) cover extra content and can
  be rejected by players — never make a required quest depend on one.
- **Parallel paths.** Several lines completable at once; never let one line gate
  all others. Don't chain category N+1's entry on category N's last quest
  unless the content needs it; use a category `dependency` only for real
  stage gates (e.g. the Nether tab unlocks after "Light the Portal").
- **Progressive reveal.** Later quests can set `"hiddenUnderDependency": true`
  so they appear only once their dependencies are claimed; keep the next step
  visible so players see where a line goes.
- **Forks.** "Choose one path" = sibling quests listing each other in
  `incompatible_dependencies`; claiming one locks the rest. Use sparingly and
  say so in both descriptions.
- **Prune.** Cut filler. Fewer, better quests are easier to balance and to
  maintain when mods update.

## 3. Objective design

- Quest the *end* items, not every intermediate craft step.
- Merge near-identical goals into one objective with `acceptedItems` /
  `acceptedMobs` (counts are summed) or an item tag (`#c:ingots/brass`).
- Progress from checklists to problems: early quests teach mechanics; later
  quests ask for automation output (`submit` 256 machine-made items, not
  "craft the machine" again).
- Don't send players on aimless hunts unless the pack is adventure-focused;
  `observe`, `biome` and `achieve` are better exploration hooks than rare drops.
- Milestone ladders: escalate counts in steps (16 → 64 → 256) across quests.
- **Detect vs take.** `collect` only checks (and remembers the best count);
  `submit` and `xp` objectives are taken on claim. Make the cost explicit in
  the description when you take things.
- Kill counts and effects are tracked globally, so a kill quest may already be
  done when it appears — that's fine for teaching quests, wrong for challenges.
- Show why a mod is worth using: the description should demonstrate the
  problem the mod solves, not just gate progress.

## 4. Dependencies

- `dependencies` lists quest ids; **all** must be claimed. There is no OR
  between dependencies: for "either A or B" make the follow-up depend on a
  shared earlier quest instead, or split it.
- Audit for cycles (A needs B needs A), unknown ids (the quest never unlocks),
  categories with no entry quest, category `dependency` pointing into its own
  tab, and required quests behind optional ones. `validate.py` reports all of
  them, plus quests listed above their own dependency.
- Keep chains shallow where possible: branch more, chain less.
- Quest ids are global across every questpack and the built-in pack: prefix
  them per category if collisions are likely (`create_wrench`).

## 5. Reward balancing

Pick a philosophy first, and apply it consistently:

- **Value equalization** — every reward roughly equally useful at every stage.
- **Pool splitting** — rewards draw from the pool for the current segment
  (by stage or by mod). Early game gives stone tools; endgame gives high-tier
  items; the two never mix.

### Reward sources: mods first

Rewards are not interchangeable filler — their *source* matters as much as
their value. Use this hierarchy:

1. **Items from the mod the quest teaches.** The Create category gives
   cogwheels, shafts and brass; the smeltery quest gives smeltery blocks. This
   proves the reward is relevant and hands the player something they now have
   a use for — it's the strongest form of the "reward what they just did"
   rule, and it mirrors the pool-splitting-by-mod pattern proven in large
   packs.
2. **Mod-adjacent vanilla** — when the mod itself has nothing suitable at that
   tier (e.g. a blast furnace or XP for a smeltery-adjacent quest).
3. **Generic vanilla** — only as a fallback when the pack's mod content isn't
   discoverable (see below); pick stage-appropriate, genuinely useful items
   and say in your output that you fell back.

Rules that fall out of this ordering:

- **Each category has its own reward palette** drawn from its mod, consistent
  in both value and source within the category.
- **Good ≠ high-tier.** Don't hand out mod A's endgame item inside mod B's
  early category just because it's valuable — the tier gate beats raw value,
  and the cumulative-reward audit (below) will flag it anyway.
- **Cover the cost.** If a quest effectively costs the player 30 of something,
  the reward should be worth at least that much (or refund the remainder, e.g.
  quest needs 6, reward the other 24).
- **No junk.** Rotten flesh, sticks, surplus seeds, and "boring vanilla filler
  in a mod category" are audit failures. Every reward should be an item a
  player would be glad to receive at that milestone.
- **Rare tiers must be worth hoping for.** A random pool's rare entry should
  be the item players *want* (premium mod item, high enchant), not iron ingots.

### Selecting rewards mechanically

The judgment rules above work, but they're exactly where generators and
distracted authors fail: a book where rewards feel dealt at random. AutoQuestGen
(an offline FTB Quests generator) fixes this with measured, mechanical checks
applied after the palette is built — adopt them as a pass over every category:

- **Namespace-match each reward to its quest.** The reward's namespace should
  match the namespace of the quest's objectives (the mod actually being
  taught). Cross-mod rewards inside a category read as random dealing even when
  they're valuable. Vanilla fallback and deliberate exception rewards
  (a "hub" quest, a category transition) are the allowed deviations — and
  should be rare enough to spot by eye in the audit pass.
- **Split each mod's palette and interleave.** Classify the mod's items by
  ID tokens: *capability* (machine, engine, controller, altar, sword, pickaxe,
  jetpack, ring, relic… — things the category is about), *usables* (furnace,
  chest, barrel, pipe, pump, battery, food…), *materials* (ingot, gem,
  crystal, alloy, shard, nugget, dust, seed…). Then pay quests with a mix:
  mostly materials, roughly one capability item per three quests (`validate.py`
  aims for ~40% of item rewards and warns outside 16–66%). Paying every
  quest with the mod's shiny machines is the "one cosmetic per category"
  exploit in reverse — it inflates progression; paying only ingots reads as
  random dealing.
- **Slide the palette window with category depth.** Sort the mod's palette by
  tier and give early quests the low end; the reachable range widens as the
  category progresses, so late quests can reach the premium tier. In practice:
  quest *i* of *n* may draw from the bottom `30% + i/n` of the sorted palette.
  `validate.py` checks this mechanically: a quest's window is the highest
  objective tier on its required chain (its own objectives and every quest it
  needs), and rewards more than 4 tiers above it are flagged.
- **Some tabs pay materials by design** (ammo for cannons, food for a kitchen
  tab, building blocks). Mark the category `"reward_profile": "materials"`
  (plan metadata the game ignores) and the capability-share check reports a
  note instead of a warning.
- **Mods without tier items still pay in their own items.** A furniture mod
  has no machines — it pays in furniture. Falling back to another mod's ingot
  for a decoration category breaks the namespace-match rule for no reason.
  Its "rest" items (anything passing the junk filter) are its palette.
- **Junk blacklist as concrete patterns**, checked on the item ID:
  color-prefixed variants (`green_*`, `light_gray_*`), music discs,
  spawn eggs, statues/banners/trophies, seasonal cosmetics (`*_xmas`,
  `*_halloween`, `*_easter`, `*_anniversary`), creative-only and debug items,
  held/GUI-model variants (`*_hand`, `*_gui`), and decorative replicas of
  progression items (miniature structures, logos). These pass naive "is it
  valuable" checks and still disappoint as payouts.
- **Order rewards against the recipe graph of the palette itself.** An item
  that is an ingredient of another rewarded item should be granted before the
  quest that grants the built item — restricted to the items actually being
  rewarded (full-pack crafting depth is too noisy to be useful).

When the reward source is an LLM or a fast pass rather than a careful author,
these mechanical rules are what keep the output from degenerating into
random-but-valuable noise. Run them as an explicit audit step, and fix any
quest that fails by swapping in a palette item at the right tier.

Three scope and handling rules, learned from real runs:

- **The capability-share target doesn't apply everywhere.** A tutorial
  category and any category whose item rewards are all vanilla legitimately
  pay no mod machines — `validate.py` only notes those. Don't strip item
  rewards from a category to duck under an
  audit threshold; that trades real payouts for a quieter report.
- **A warning is information, not an instruction.** Fix what the warning
  points at — but if the design is right and the heuristic is wrong for this
  category, state the reason and move on instead of redesigning rewards to
  silence it. Rewriting approved content to satisfy a heuristic is worse than
  the warning it clears.
- **Report deviations from the signed-off plan.** If validation forces a
  change that alters the approved plan — dependency gating semantics,
  reward items or amounts, objective changes — list every delta explicitly in
  the handoff, and re-confirm with the user before changing gate semantics.
  "Validation is clean" without the deltas hides exactly the changes the user
  cared about.

### Finding the pack's items

"Reward mod items" only works if you can actually enumerate them. Before
writing any reward, inventory the pack:

0. **KubeJS export (when the pack ships KubeJS and can be launched).** In
   game, run `/kubejs export` on 1.20.1 or `/kubejs export debug` on 1.21+
   (needs OP level 2 or singleplayer). It reloads the server with scripts
   applied, then dumps to `<gamedir>/local/kubejs/export/`:
   - `registries/item.json` — every registered item ID (vanilla + all mods)
     as a JSON object. Same pattern for `block.json`, `entity_type.json`,
     `fluid.json`.
   - `mods.json` — mod list with IDs, names and versions.
   - `errors.log` / `warnings.log` — KubeJS script errors; worth reading
     since script failures change what content actually exists.

   This is the most trustworthy inventory because it reflects the **post-
   script state**: items added by KubeJS scripts appear, removed items don't —
   something mod-jar scanning can't tell you. Limitation: IDs only, no display
   names (pair it with lang files for names). If the instance can't be
   launched, fall back to the file-based sources below. Companion commands:
   `/kubejs list_tag minecraft:item <tag>` prints a tag's contents in chat,
   `/kubejs hand` shows the held item's ID, tags and mod, and
   `/kubejs export pack_zips` (1.20.1) / `pack-folders` (1.21+) writes the
   script-generated datapack content (recipes, tags, lang) to
   `local/kubejs/exported_packs/` for offline reading.
1. **Mod list** — `mods/` folder jar names, the pack's modlist/config, or the
   mod source tree if you're working in it.
2. **Lang files** (best offline single source) — inside each mod's resources,
   `assets/<namespace>/lang/en_us.json` lists every registered item as
   `item.<ns>.<id>` / `block.<ns>.<id>` keys with human-readable names. One
   file gives you the whole catalog without reading code.
3. **Recipes** — `data/<namespace>/recipe(s)/*.json` double as a tier map:
   recipes for late items depend on mid-tier items, so the dependency graph
   *is* the mod's progression. Classify items by their position in it.
4. **Tags** — `data/<namespace>/tags/item/*.json` reveal item families
   (`#c:storage_blocks`, ore tags) and interchangeable sets.
5. **Pack-specific content** — KubeJS scripts (`kubejs/server_scripts/`,
   `kubejs/startup_scripts/`) where packs add or alter items, and existing
   configs. Read these even when you already ran the KubeJS export: the
   scripts explain *why* items were added/removed and often reveal the pack's
   intended progression.
6. **Web fallback** — mod wiki/Modrinth pages when only the mod *name* is
   known and no files are available. Versions drift; verify IDs before using.

Build a per-mod item list ranked by tier from these sources, and treat it as
the reward palette for that mod's category. If a mod's content can't be found
at all, use the vanilla fallback and note it. Prefer IDs sourced from a KubeJS
export or recipe files over guessed IDs — a wrong item ID in a reward fails
silently at claim time.

### Building the recipe graph

The tier ranking (and with it the depth-scaled palette window) comes from the
**recipe dependency graph**: an edge from each recipe's output to its
ingredients. The KubeJS registry export does *not* contain this — it lists
IDs flat, with no ordering — so build the graph explicitly.

**Primary: a JEI export.** It shows recipes exactly as the game does (KubeJS,
datapacks, other mods' overrides); build the graph from it with the bundled
`scripts/pack_graph.py`:

```bash
# 1. is the export current? (no game launch; exit 0 fresh, 1 stale, 3 missing)
mcdev export-recipes --pack <id> --check
# 2. stale/missing: ASK the user first, this launches their real game
mcdev export-recipes --pack <id>
# 3. build the graph (picks up quests/.work/<id>/jei_export by itself);
#    explicit scratch paths, never inside the pack
python3 <skill>/scripts/pack_graph.py <pack> \
  -o quests/.work/<id>/boundless/quest_graph.json --stage quests/.work/<id>/stage
# fallback: no export possible (CI, non-NeoForge pack, no game): jar scan, PARTIAL
python3 <skill>/scripts/pack_graph.py <pack> --offline \
  -o quests/.work/<id>/boundless/quest_graph.json --stage quests/.work/<id>/stage
# an instance with real jars elsewhere: pass -o outside the pack too
python3 <skill>/scripts/pack_graph.py <instance>/mods -o <scratch>/quest_graph.json
# optional, jar scan only: vanilla tags via --vanilla-dir <unpacked mcmeta data dir>
```

Always pass `-o`. Without it the graph (tens of MB) lands next to the target
— `<target>/quest_graph.json`, or the mods folder's parent — which for a
real instance is inside the pack and would get shipped. Packwiz packs default
to a stage under `~/.cache/questgen/` (shared with questgen); see packwiz.md.

**Graph keys.** Always present: `items`, `display_names`, `recipes`, `edges`,
`tiers`, `tags`, `palettes`, `loot`, `obtainable_from_loot`, `mod_metadata`,
`coverage`, `boundless`. Added by the JEI source (absent in old or offline
graphs; consumers must treat them as optional):

- `source` (`"jei"` or `"jar"`), `partial` (true for the jar scan),
  `jei_export` (path, signature, FRESH/STALE state of the export used).
- `categories` — JEI recipe categories with a `kind` (`production`,
  `display`, `world`) and recipe counts; display-only categories (info, anvil
  repair, previews) produce no obtain route. Each recipe carries `category`,
  `slots` and `machines`.
- `machines` — machine item -> the categories it is the catalyst of.
- `world_sources` — item -> worldgen ore/plant/mob/dungeon sources (JER).
- `fluids` — keyed `fluid:<id>`; fluids appear as ingredients/outputs with
  amounts. A fluid is not an item: quests use its bucket item.
- ingredient kind `any_of` (explicit alternative list with a `total`) next to
  `item`, `tag` and `fluid`.
- `progression_tier` and `progression_gate` — the craft depth raised by the
  machine, heat and dimension an item needs (`gate` says why). **Use
  `progression_tier` for tier windows and reward palettes** (validate.py,
  palette.py and discover.py already prefer it); `tiers` stays the plain
  craft depth.
- `hidden_items` — items JEI hides (creative/internal). Do not make them
  objectives unless a recipe or loot gives them a legitimate route.

The jar scanner is a vendored fork of [mckg-build](https://github.com/Goldferret/mckg-build)
(MIT; the upstream PyPI wheel is broken — always install from git, which is
why the fork is bundled) and produces one JSON with:

- `items` + `display_names` — item inventory per namespace (lang keys) plus
  every recipe output, with human-readable names for quest text
- `recipes` — one entry **per recipe file** (never a per-output union), with
  typed extraction for modded recipe shapes (Create, Thermal, TiC, Botania,
  FarmersDelight, Modern Industrialization, …) and `neoforge:conditions`
  evaluation
- `edges` — output → resolved ingredient items; `#tag` ingredients resolved
  recursively against the tags found in the jars (both the `/tags/item/`
  1.21+ and `/tags/items/` 1.20.1 folder spellings)
- `tiers` — per-item **earliest-obtainable depth**: the cheapest crafting
  route from base materials, tags contributing their easiest member. This is
  cycle-proof by construction (conversion webs in big packs make
  longest-chain depth saturate at the cap — the fork measures 0 items above
  tier 12 on a 400-mod pack where the naive DFS put 833 at the cap)
- `palettes` — per-mod capability/usables/materials/rest reward palettes,
  junk-filtered and tier-sorted. Print one compactly with
  `scripts/palette.py <quest_graph.json> <modid>` (add a `max_tier` to clip
  the window, `--list` to enumerate namespaces) — plan rewards from this
  output instead of scanning the full item inventory.
- `loot` + `obtainable_from_loot` — loot-table drops, so uncraftable rewards
  (boss uniques, chest loot) can be checked for a legitimate obtainment path
- `boundless` — the Boundless: Quests jar and version (or `{"jar": null}`
  and a loud warning when the mod is not in the pack: questpacks would not
  load), the IDs of its built-in vanilla quests, whether the LevelUp mod is
  present, the entity / effect / biome / dimension / advancement /
  loot-table IDs found in the jars, and `advancement_tree` (every
  advancement outside `recipes/`: `parent`, `title`, `description`, `icon`,
  `frame`, `hidden`, `display: false` for technical ones, `triggers`, and the
  item / block / tag IDs its criteria name). `validate.py` checks `kill`, `effect`,
  `biome`, `dimension`, `achieve` targets and loot-table rewards against it
  (`minecraft:` IDs from the vanilla client jar when the scan finds it in the
  Prism libraries, or from `--vanilla-dir`).
- `coverage` — recipes per source, null-result recipe types (modded schemas
  the extractor could not resolve), bad JSON files, unresolved tags. Read it:
  it tells you what the graph doesn't know.

**KubeJS-scripted packs (jar-scan graphs only).** A JEI export already shows
what scripts add, remove or replace; nothing more is needed. Scripts can
change recipes, so a jar-only graph is approximate. `pack_graph.py` warns loudly when it finds
`kubejs/server_scripts/` content without a `--dump` (and points at an
existing dump if one is there) — don't ship a graph built over that warning.
The fork accepts `--dump <pack>/kubejs/dumps`:
an authoritative post-script recipe dump that overrides jar recipes. To
produce it, the user copies the bundled `scripts/zz_recipe_dump.js`
(vendored from mckg-build) into the pack's `kubejs/server_scripts/`, starts
the game once, and stops it — the dump lands in `kubejs/dumps/` and the
script should then be removed from the pack. Without a dump, read the pack's
`kubejs/server_scripts/` yourself: script-*added* recipes merge as extra
edges, script-*removed* recipes should be struck from the graph (no dump
shows removals).

**Fallback (script can't run):** do the scan by hand — same rules the script
encodes. Read `data/<ns>/recipe*/​*.json` in each jar (including nested
`META-INF/jarjar/` jars — some mods ship their content only there), record
`output → {ingredients}` per file, skip `data/<ns>/advancements/` (recipe
*unlock* advancements, not recipes), resolve tags from jar tag files, and
keep one entry per recipe file.

**Computing tiers from the graph:** the script's `tiers` map gives
earliest-obtainable depths for everything. When ordering the palette itself,
restrict the ordering to the items actually being rewarded so ingredients
always rank before what they build.

Practical rules:

- Tie rewards to what the player just did (smelter quest → smeltery blocks, not
  food), and chain rewards into later requirements (bone meal now, flower quest
  later).
- Scale with effort: early quests 3–8 starter items or ~100 XP; mid quests
  10–20 components/machines or 250–500 XP; late quests premium items or
  levels; save one unique item for the book's final quest.
- Keep amounts consistent within a category.
- Watch for reward inflation — the classic complaint: rewards that hand over
  late-game capability (dragon egg, ender chest, netherite) far earlier than a
  player could earn it. Boundless progress is per player, but **quest
  completion scrolls** let everyone who claimed a quest craft one scroll that
  gives another player a free claim *with rewards* (dependencies still
  apply). With high-value rewards, consider `Functionality.enableQuestScrolls
  = false` in `config/boundless-common.toml`.
- **Repeatable quests** (dailies, turn-ins) need rewards scaled to the repeat
  cost; the player restarts them after claiming and claims again. The first
  claim already satisfies dependents, so they are safe as gates only for that
  first claim.
- **Audit pass:** walk the book in order, list cumulative rewards at each
  milestone, and compare against what a player could legitimately have by then.
  In the same pass, run the mechanical selection checks (namespace match,
  palette interleave, depth window, junk blacklist) from "Selecting rewards
  mechanically" above, and check every reward is a *wanted* item at that
  stage — not filler that happens to have value.

## 6. Randomness

Boundless has no weighted random pools or choice rewards (rewards.md):

- `acceptedItems` on a reward item rolls each unit uniformly — only list items
  of similar value, and state the odds.
- Weighted pools come from loot tables (`lootTables`); prefer the mod's own
  tables (dungeon chests, archaeology) or ship one via a datapack loader.
- "Choose your reward" = mutually incompatible optional quests.
- Never gate required progression behind a random outcome.

## 7. Quest text

- Lead with the task and the why. Every quest gets a description of a few
  lines; add a closing note with alternatives or progression remarks.
- Write for newcomers to modded Minecraft. Assume zero mod knowledge.
- There are no quest links: name the other quest ("see *Andesite Alloy*").
- Use `\n\n` between paragraphs; let lines wrap.
- Style codes (`/o` gold, `/l` bold, `/x` reset) help when used consistently —
  e.g. highlight mod names in gold and the key item in aqua, always closing
  with `/x`. Never write `and/or`, `km/h`, `R&D` or `/command` in text: they
  are codes (quest-json.md "Text").
- Proofread. Typos in the first ten quests undermine trust in the whole book.

## 8. Workflow and testing

1. Structure first: categories → sub-categories → entry quests → spine.
2. Fill objectives, then rewards (from `scripts/palette.py`), then text.
   Check IDs while drafting:
   `python3 <skill>/scripts/validate.py <graph> --check-ids <file-or-dir>`
   (exit 1 on an unknown ID, 3 if some `minecraft:` IDs could not be verified).
3. Run `python3 <skill>/scripts/validate.py <plan-or-pack> <graph>` until it
   exits 0; review warnings.
4. In game: `/boundless reload` after copying files (no restart needed), then
   `/boundless complete <id>` / `/boundless redeem <id>` / `/boundless reset
   all` to walk the book; play a fresh survival world for pacing.
5. Editing in game: the editor (operators) writes the same files under
   `config/boundless/questpacks/`, keeps backups in `config/boundless/backups/`
   and rewrites JSON in its canonical form (drops unknown keys such as
   `status`). If the user edits in game, copy the files back into the plan
   before the next bulk write.
6. Keep questpack JSON in version control; back up before mass renames.

### Presenting the plan (HTML preview)

```bash
python3 <skill>/scripts/render_book.py quests/boundless/<pack> [--graph <graph>]
python3 <skill>/scripts/render_book.py <pack> [--graph <graph>]
```

Plan dirs render to `quests/.work/<pack>/boundless/plan_preview.html`, packs
to `.../book_preview.html` (never into the pack or the committed plan). Tabs
follow category `order`, quests follow file order, descriptions show their
style codes, tree categories get a node map. Vanilla item icons load from
minecraft.wiki unless `--no-online-icons`.

**Plan dir** — the plan is a real questpack root, so promotion is a copy
(clear the live questpack first: a file renamed or dropped in the plan would
otherwise stay behind and load as a duplicate; copy in-game editor changes
back into the plan before clearing):

```
quests/boundless/<pack>/
  boundless/pack.json
  data/<ns>/quests/categories/<category>.json
  data/<ns>/quests/sub-category/<NN>-<sub>.json
  data/<ns>/quests/<category>/<NNN>-<quest>.json
```

```bash
rm -rf <pack>/config/boundless/questpacks/<pack>
mkdir -p <pack>/config/boundless/questpacks/<pack>
cp -rf quests/boundless/<pack>/. <pack>/config/boundless/questpacks/<pack>/
```

Each file may carry `"status"` (`planned` → `written` → `validated` →
`tested`); the renderer shows badges and counts, the validator warns on other
values, the mod ignores it. Keep the plan as the source of truth and update
statuses as work advances.

## 9. Full quality checklist

- Every quest reachable; every category has an entry quest; no cycles, no
  unknown dependency ids; no category locked behind its own quest.
- No required quest depends on an optional one; forks are explicit.
- Difficulty and rewards rise steadily; cumulative reward audit passes.
- No objective requires something the player can't yet obtain; consumed
  objectives (`submit`, `xp`, `type: submission`) are said so in the text.
- Files numbered so the list reads in progression order.
- Text explains the why; no accidental `/x` or `&x` codes; proofread.
- Rewards drawn from the pack's mods at the player's tier (vanilla only as a
  documented fallback); no junk; finale unique from the flagship mod; no tag
  rewards; `acceptedItems` odds stated.
- IDs verified against the graph (`validate.py` with the quest graph).
- Built-in vanilla questpack deliberately on or off; Boundless installed on
  both sides and not optional; runtime folders (`backups/`, `quest_state/`,
  `pins/`, `exports/`) not shipped.
- `validate.py` exits 0; warnings fixed or consciously accepted.
