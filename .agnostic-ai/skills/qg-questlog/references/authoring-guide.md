# Quest book authoring guide (Questlog)

Design guidance distilled from community quest-book experience (GTNH, FTB, ATM,
Cobblemon, Crimson Arcana post-mortems). Questlog is list- and chapter-based —
there is no spatial graph — so "layout" here means ordering, chaining and
chapter placement rather than screen coordinates.

## 1. Planning the progression

- Outline the route before writing: list mods, mark main-path vs optional,
  define stages (early: hand tools, limited ores, starter food; mid: machines
  or magic, nether travel, automation; late: high-tier power, bosses).
- Each mod's own advancement tree is a good guide to its intended order.
- Wherever a player needs outside knowledge, plan a quest that explains it —
  the quest book substitutes for a wiki.
- Decide pacing across mods: finish one mod before the next, or reach a
  milestone and return. Either is fine; be consistent and signpost the return.

## 2. Chapters and structure

- One chapter per mod or per progression stage. Group with `order` (lower =
  earlier tab). Keep the `main` chapter focused: use `include_in_main` for a
  small "welcome + essentials" set, not everything.
- **Visible chapter entries.** Each chapter needs at least one entry quest
  available immediately: set `hidden: false` and `prerequisites: []`. Parallel
  entry quests are fine; do not gate all of a chapter's first quests on another
  quest or chapter, and keep the chapter tab itself visible.
- **Spine and branches.** In list terms: a left-to-right reading order of
  milestones (`sort_order` ascending), with side quests branching off each
  milestone. Put quests that introduce a mod's big feature at the spine; side
  quests cover optional content.
- **Parallel paths.** Several lines completable at once; never let one line gate
  all others. Interleave chapters rather than chaining chapter N+1's entry on
  chapter N's last quest when the content doesn't actually require it.
- **Progressive reveal.** Chain quests after the entry quests with
  `quest_complete` prerequisites so each chapter's later quests appear as
  earlier ones complete; use
  `hide_when_empty` on optional chapters.
- **Transition quests.** End each chapter with a quest that points at the next
  (description quest-link, or a shared transition quest referenced from both
  chapters via `include_in_main`/chapter placement).
- **Prune.** Cut filler. Fewer, better quests are easier to balance and easier
  to maintain when mods update. A tutorial chapter plus a Tips & Tricks line is
  worth more than 300 generated quests.

## 3. Task (objective) design

- Quest the *end* items, not every intermediate craft step.
- Merge near-identical goals with an `or` group ("64 wheat OR 10 creeper kills").
- Progress from checklists to problems: early quests teach mechanics; later
  quests ask for automation output (e.g. deliver 64 machine-made items, not
  "craft the machine" again).
- Don't send players on aimless hunts for items unless the pack is
  adventure-focused. Hidden/secret quests (`hidden: true` +
  `visit_position` prerequisite) are the exception and should be rare.
- Use milestone ladders: escalate counts in steps (10 → 64 → 256) tied to short,
  mid and long sessions rather than one huge number.
- Consuming vs detecting: Questlog's item objectives **detect**, they don't
  take the items. If a quest should cost the items, either design around it
  (description: "keep 10 on hand") or accept the detect-only behavior.
- Show why a mod is worth using: the quest text should demonstrate the problem
  the mod solves, not just gate progress.

## 4. Dependencies

- Prerequisites are objective objects; `questlog:quest_complete` is the
  standard link. All listed prerequisites must complete (`and` semantics); wrap
  alternatives in an explicit `or`.
- Audit for: cycles (A needs B needs A), unreachable quests (prerequisite chain
  that never starts), chapters with no entry quest, and accidental locks (a
  prerequisite that requires the *outcome* of a quest that requires it).
- Keep chains shallow where possible: a 20-deep chain means 20 quests before
  the interesting part; branch more, chain less.
- Hidden quests can be prerequisites — useful for secrets that gate a reward,
  but never gate a *required* progression step behind a secret.

## 5. Reward balancing

Pick a philosophy first, and apply it consistently:

- **Value equalization** — every reward roughly equally useful at every stage.
- **Pool splitting** — rewards draw from the pool for the current segment
  (by stage or by mod). Early game gives stone tools; endgame gives high-tier
  items; the two never mix.

### Reward sources: mods first

Rewards are not interchangeable filler — their *source* matters as much as
their value. Use this hierarchy:

1. **Items from the mod the quest teaches.** The Create chapter gives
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

- **Each chapter has its own reward palette** drawn from its mod, consistent
  in both value and source within the chapter.
- **Good ≠ high-tier.** Don't hand out mod A's endgame item inside mod B's
  early chapter just because it's valuable — the tier gate beats raw value,
  and the cumulative-reward audit (below) will flag it anyway.
- **Cover the cost.** If a quest effectively costs the player 30 of something,
  the reward should be worth at least that much (or refund the remainder, e.g.
  quest needs 6, reward the other 24).
- **No junk.** Rotten flesh, sticks, surplus seeds, and "boring vanilla filler
  in a mod chapter" are audit failures. Every reward should be an item a
  player would be glad to receive at that milestone.
- **Rare tiers must be worth hoping for.** A random pool's rare entry should
  be the item players *want* (premium mod item, high enchant), not iron ingots.

### Selecting rewards mechanically

The judgment rules above work, but they're exactly where generators and
distracted authors fail: a book where rewards feel dealt at random. AutoQuestGen
(an offline FTB Quests generator) fixes this with measured, mechanical checks
applied after the palette is built — adopt them as a pass over every chapter:

- **Namespace-match each reward to its quest.** The reward's namespace should
  match the namespace of the quest's objectives (the mod actually being
  taught). Cross-mod rewards inside a chapter read as random dealing even when
  they're valuable. Vanilla fallback and deliberate exception rewards
  (a "hub" quest, a chapter transition) are the allowed deviations — and
  should be rare enough to spot by eye in the audit pass.
- **Split each mod's palette and interleave.** Classify the mod's items by
  ID tokens: *capability* (machine, engine, controller, altar, sword, pickaxe,
  jetpack, ring, relic… — things the chapter is about), *usables* (furnace,
  chest, barrel, pipe, pump, battery, food…), *materials* (ingot, gem,
  crystal, alloy, shard, nugget, dust, seed…). Then pay quests with a mix:
  mostly materials, roughly one capability item per three quests (`validate.py`
  aims for ~40% of item rewards and warns outside 16–66%). Paying every
  quest with the mod's shiny machines is the "one cosmetic per chapter"
  exploit in reverse — it inflates progression; paying only ingots reads as
  random dealing.
- **Slide the palette window with chapter depth.** Sort the mod's palette by
  tier and give early quests the low end; the reachable range widens as the
  chapter progresses, so late quests can reach the premium tier. In practice:
  quest *i* of *n* may draw from the bottom `30% + i/n` of the sorted palette.
- **Mods without tier items still pay in their own items.** A furniture mod
  has no machines — it pays in furniture. Falling back to another mod's ingot
  for a decoration chapter breaks the namespace-match rule for no reason.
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

- **The capability-share target doesn't apply everywhere.** The default
  (tutorial) chapter and any chapter whose item rewards are all vanilla
  legitimately pay no mod machines — `validate.py` skips the interleave
  warning there. Don't strip item rewards from a chapter to duck under an
  audit threshold; that trades real payouts for a quieter report.
- **A warning is information, not an instruction.** Fix what the warning
  points at — but if the design is right and the heuristic is wrong for this
  chapter, state the reason and move on instead of redesigning rewards to
  silence it. Rewriting approved content to satisfy a heuristic is worse than
  the warning it clears.
- **Report deviations from the signed-off plan.** If validation forces a
  change that alters the approved plan — prerequisite gating semantics,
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
the reward palette for that mod's chapter. If a mod's content can't be found
at all, use the vanilla fallback and note it. Prefer IDs sourced from a KubeJS
export or recipe files over guessed IDs — a wrong item ID in a reward fails
silently at claim time.

### Building the recipe graph

The tier ranking (and with it the depth-scaled palette window) comes from the
**recipe dependency graph**: an edge from each recipe's output to its
ingredients. Build it from a JEI export, which shows recipes exactly as the
game does (KubeJS, datapacks, other mods' overrides):

```bash
# 1. is the export current? (no game launch; exit 0 fresh, 1 stale, 3 missing)
mcdev export-recipes --pack <id> --check
# 2. stale/missing: ASK the user first, this launches their real game
mcdev export-recipes --pack <id>
# 3. build the graph (picks up quests/.work/<id>/jei_export by itself);
#    explicit scratch paths, never inside the pack
python3 <skill>/scripts/pack_graph.py <pack> \
  -o quests/.work/<id>/quest_graph.json --stage quests/.work/<id>/stage
# fallback: no export possible (CI, non-NeoForge pack, no game): jar scan, PARTIAL
python3 <skill>/scripts/pack_graph.py <pack> --offline \
  -o quests/.work/<id>/quest_graph.json --stage quests/.work/<id>/stage
# an instance with real jars elsewhere: pass -o outside the pack too
python3 <skill>/scripts/pack_graph.py <instance>/mods -o <scratch>/quest_graph.json
```

Always pass `-o`. Without it the graph (tens of MB) lands next to the target
— `<target>/quest_graph.json`, or the mods folder's parent — which for a
real instance is inside the pack and would get shipped. Packwiz packs default
to a stage under `~/.cache/questgen/`; see packwiz.md.

**Graph keys.** Always present: `items`, `display_names`, `recipes`, `edges`,
`tiers`, `tags`, `palettes`, `loot`, `obtainable_from_loot`, `mod_metadata`,
`coverage`, `questlog_schema`. Added by the JEI source (absent in old or
offline graphs; consumers must treat them as optional):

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

It is a vendored fork of [mckg-build](https://github.com/Goldferret/mckg-build)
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
- `questlog_schema` — the Questlog mod's real objective/reward schema read
  from its jar: registered type ids (lang editor-label keys ∪ registry-class
  names), per-type field vocabulary (class constant pools + preset JSONs +
  display-data fields), and the mod version — or `{"jar": null}` when the
  Questlog mod is not in the pack (the scanner warns loudly; quest
  definitions will not load in such a pack). The validator cross-checks
  book types/fields against this when present.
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
- Keep amounts consistent within a chapter.
- Watch for reward inflation — the classic complaint: rewards that hand over
  late-game capability (dragon egg, ender chest, netherite) far earlier than a
  player could earn it. In team play this is amplified because progress is
  shared: duplicated high-value rewards are overpowered.
- **Repeatable quests** (dailies, turn-ins) need rewards scaled to the repeat
  cost, and must never be progression gates — repeatable quests can be reset
  by the player and re-claimed. **Global quests** pay out once, to whoever
  claims; see quest-json.md for the shared-instance semantics before using one.
- **Audit pass:** walk the book in order, list cumulative rewards at each
  milestone, and compare against what a player could legitimately have by then.
  In the same pass, run the mechanical selection checks (namespace match,
  palette interleave, depth window, junk blacklist) from "Selecting rewards
  mechanically" above, and check every reward is a *wanted* item at that
  stage — not filler that happens to have value.

## 6. Random pools

See rewards.md for the schema and math. Design rules:

- Only relevant items in the pool; theme pools by stage or mod.
- Weights reflect value; document the resulting percentages.
- Prefer `empty_weight: 0` unless "you may win nothing" is the intended
  punishment (gambling crates).
- Tiers (common/uncommon/rare/epic) with consistent drop rates across the pack
  beat ad-hoc numbers.
- Offer `choice` where fairness matters; `random` is for spice, not gates.
- Never gate required progression behind a random outcome.

## 7. Quest text

- Lead with the task and the why. Every quest gets a description; keep it a few
  lines, not a wiki page. Add a closing note with alternatives, progression
  remarks, or the author's opinion ("If you prefer X, skip to quest Y").
- Write for newcomers to modded Minecraft. Assume zero mod knowledge.
- Use quest links (`[text](quest:quest_id)`) for cross-references instead of
  restating information that lives in another quest.
- Let text wrap; don't fight the layout with manual breaks.
- Color/emphasis conventions help if applied consistently (e.g. highlight mod
  names, task-relevant facts) — use description text components or keep plain
  text and let the palette defaults do the work.
- Proofread. Typos in the first ten quests undermine trust in the whole book.

## 8. Workflow & testing

1. Turn on structure first: chapters → entry quests → milestone chain.
2. Fill objectives, then rewards — plan them from `scripts/palette.py`
   output — then text. While writing, check item IDs draft-time with
   `python3 <skill>/scripts/validate.py <config dir> quest_graph.json
   --check-ids <file-or-dir>` (exit 1 on any unknown ID, 3 if some `minecraft:` IDs could not be verified).
3. Run the bundled validator: `python3 <skill>/scripts/validate.py <config dir>
   quest_graph.json` — it catches structural errors (references, reachability,
   field types) and runs the mechanical reward audit. Fix and re-run until
   clean, before going in game. Chapters entered through another chapter's
   `quest_complete` chain are fine — only genuinely unreachable quests error.
4. `/ql reload` after every batch; fix parse errors immediately (broken quests
   show up as "Broken Quest (<id>)" entries).
5. Test with `/ql open`, `/ql trigger <quest>`, `/ql progress complete <quest>`,
   `/ql progress reset all`. Walk the book as a player too: fresh world, no
   creative, checking pacing and dead ends.
6. Keep quest JSON in version control; back up before bulk edits (renames,
   mass find/replace on IDs).

### Presenting the plan (HTML preview)

For sign-off (step 5) and visual review (step 8), render a self-contained HTML
page with the bundled renderer. A plan dir and a book render the same way:

```bash
python3 <skill>/scripts/render_book.py <plan-dir> [-o out.html] [--graph quest_graph.json]
python3 <skill>/scripts/render_book.py <config-dir> [-o book_preview.html] [--graph quest_graph.json]
```

`--graph` enables display names and flags unknown item IDs (warnings only;
`validate.py` is authoritative). Vanilla item icons load lazily from
minecraft.wiki by default and fall back to initials when offline; pass
`--no-online-icons` for a fully offline page. For a plan dir under
`quests/questlog/<pack>/` the default output is
`quests/.work/<pack>/plan_preview.html` (never inside the committed plan dir).

**Plan dir** (input for plan mode) — the plan is *real Questlog JSON*, the same
files and schema as the live book, so promoting an approved plan is a copy into
`<pack>/config/questlog/` with no translation. File paths are the IDs:

```
quests/questlog/<pack>/
  chapters/<chapter>.json          # questlog:<chapter>
  quests/<chapter>/<quest>.json    # questlog:<chapter>/<quest>
```

`quests/questlog/<pack>/chapters/main.json`:

```json
{
  "name": "First Steps",
  "icon": { "item": "minecraft:compass" },
  "order": 0,
  "default_chapter": true,
  "status": "written"
}
```

`quests/questlog/<pack>/quests/main/get_wood.json` (the step-5 sign-off line is
just title + objective + headline reward + sort_order + prereqs read off this
file):

```json
{
  "title": "Get Wood",
  "description": "Every factory starts with a log. Punch a few trees, then craft an axe so the next ones are faster.",
  "icon": "minecraft:oak_log",
  "chapter": "main",
  "sort_order": 10,
  "prerequisites": [],
  "objectives": [
    { "type": "questlog:item_obtain", "item": "#minecraft:logs", "required_amount": 16 }
  ],
  "rewards": [
    { "type": "questlog:item", "item": "minecraft:wooden_axe", "count": 1 }
  ],
  "status": "planned"
}
```

The optional `status` key is plan metadata, not game data: `planned` ->
`written` -> `validated` -> `tested`. The game ignores unknown keys, the
renderer shows it as a color-coded badge on every quest card/table row and in
the chapter header (and as per-status counts in the page header), and
`validate.py` warns — never errors — on values outside that set. Keep the plan
dir on disk: it is the source of truth for bulk writes and phase-2 resumption,
and deviations stay diffable against the sign-off copy.

Validate and preview the plan dir directly (no separate plan schema, no
translation step):

```bash
python3 <skill>/scripts/validate.py <plan-dir> quest_graph.json
python3 <skill>/scripts/render_book.py <plan-dir> -o quests/.work/<pack>/plan_preview.html
```

The old one-file custom plan JSON (`pack_name` + `chapters[].quests[]` with
compact strings like `item_obtain create:andesite_alloy x10`) is deprecated and
kept read-only so an old local file still previews.

## 9. Full quality checklist

- Every quest reachable; each chapter has an entry point; no cycles.
- Difficulty and rewards rise steadily; cumulative reward audit passes.
- No task requires something the player can't yet obtain.
- Parallel paths exist; no single line gates everything.
- Text explains the reason, not only the requirement; every quest has a
  description; proofread.
- Random pools themed, weights documented, `empty_weight` justified.
- Rewards drawn from the pack's mods at the player's current tier (vanilla
  only as documented fallback); no junk or filler; finale unique from the
  flagship mod; custom loot tables verified to exist and tested.
- Reward IDs verified against a real inventory source (KubeJS export's
  `registries/item.json`, recipe files, or lang files) — the validator does
  this automatically when given the quest graph.
- `scripts/validate.py` exits clean (0 errors) before the book goes in game;
  warnings reviewed and either fixed or consciously accepted.
- Recipe graph built with the bundled `scripts/pack_graph.py` (or by hand,
  same rules); tiers computed from it; graph-restricted ordering used
  for the palette window; KubeJS script recipes/removals accounted for
  (dump or script read).
- Reward obtainability: every craftable reward tiered; every uncraftable
  reward has a loot source (checked by the validator against the graph).
- Mechanical pass done: reward namespaces match the objective mod or a related
  content namespace recorded in mod metadata; relevant vanilla and parent-mod
  support rewards are okay. Capability items interleaved with materials (~1 in
  3, not all); mixed chapters with enough rewards are audited, while small or
  single-category chapters get a note;
  palette window slides deeper with chapter depth; junk blacklist patterns
  checked on item IDs.
- No repeatable quest is a progression gate; global-quest payouts designed for
  a single collector.
- Chapter tabs ordered sensibly; optional chapters `hide_when_empty`.
- No filler: every quest teaches, gates, or rewards meaningfully.
