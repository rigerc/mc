---
name: qg-boundless
description: >-
  Author, edit, balance, validate and preview quest books for the Boundless:
  Quests Minecraft mod (ReviloDev, `boundless-quests` on Modrinth) — questpacks
  under config/boundless/questpacks/, categories, sub-categories, quest JSON
  with dependencies, completion targets (collect, submit, kill, achieve,
  effect, observe, biome, dimension, check, xp, field) and rewards (items, XP,
  commands, loot tables). Use this skill whenever the user mentions Boundless,
  Boundless Quests, questpacks, config/boundless, /boundless commands, or asks
  to create, fix, balance or port a questline for a pack that uses Boundless —
  even if they only say "quests" and the pack has Boundless rather than
  Questlog or FTB Quests.
---

# Boundless quest authoring

Boundless: Quests is a quest book mod driven by plain JSON. A **questpack**
holds **categories** (tabs, shown as a list or a node tree), optional
**sub-categories** (collapsible groups in a list) and **quests**. A quest has
`dependencies` (other quests that must be *claimed* first), `completion`
targets (all must be met), and a `reward` block. The server loads questpacks
and syncs them to clients; progress is per player.

The quest book's first job is to **teach the pack's progression and introduce
its mods**; lore and challenge come second.

This is the Boundless twin of the `qg-questlog` skill (Questlog). Same workflow,
scanner and reward audit; different files, schema and semantics. If the pack
uses Questlog, use `qg-questlog` instead.

## Where things live

| Item | Location (`<qp>` = questpack root) | ID |
|------|----------|----|
| Questpack | `<game>/config/boundless/questpacks/<name>/` + `boundless/pack.json` | folder name |
| Category | `<qp>/data/<ns>/quests/categories/<file>.json` | its `"id"` field |
| Sub-category | `<qp>/data/<ns>/quests/sub-category/<NN>-<file>.json` | `"id"` (per category) |
| Quest | `<qp>/data/<ns>/quests/<category>/<NNN>-<file>.json` (any depth) | `"id"`, else file name; **global** |

- **For a packwiz pack `<game>` is the pack folder** (`<pack>`, the one
  holding `pack.toml`; in a multi-pack repo usually `packs/<id>/`): the live
  book is `<pack>/config/boundless/questpacks/<id>/` with namespace `<id>`
  unless the user picks other names. Ask which pack only if it is unclear.
- **Default layout for plans and scratch output** (at the project root, never
  inside a pack folder; `<id>` = the pack id, its folder name). If the
  project's own instructions (`CLAUDE.md`, `AGENTS.md`) name other paths, use
  those:

  | What | Path | Git |
  |------|------|-----|
  | Approved plan + progress, a real questpack root | `quests/boundless/<id>/` (`boundless/pack.json`, `data/<ns>/quests/...`) | committed |
  | Quest graph, `.mods.md`, previews, reports | `quests/.work/<id>/boundless/` | ignored |
  | Staged packwiz instance (shared with qg-questlog) | `quests/.work/<id>/stage/` | ignored |

  The plan dir has exactly the shape of a live questpack, so promoting it is a
  plain copy. Clear the live questpack first, or files renamed or dropped in
  the plan stay behind and load as duplicates (copy any in-game editor changes
  back into the plan before you do):
  `rm -rf <pack>/config/boundless/questpacks/<id> && mkdir -p <pack>/config/boundless/questpacks/<id> && cp -rf quests/boundless/<id>/. <pack>/config/boundless/questpacks/<id>/`.
  Mark progress with an extra `"status"` key on each category, sub-category
  and quest: `planned` → `written` → `validated` → `tested` (the mod ignores
  it; `render_book.py` shows badges; `validate.py` warns on other values).
  Always pass explicit paths (`-o quests/.work/<id>/boundless/quest_graph.json
  --stage quests/.work/<id>/stage`), never the `~/.cache` defaults.
- **List order is the file path**: number quest files (`010-`, `020-`, gaps
  for inserts) and sub-category files zero-padded (`01-`, `02-`: with `1-` …
  `10-` the list puts 10 before 2). Tabs sort by `order`.
- **Quest IDs are global** across all questpacks and the built-in vanilla pack
  (25 quests, category `minecraft`). Renaming an `id` breaks every
  `dependencies` / category `dependency` that names it. Set
  `[UI] enableBuiltinQuestPack = false` in `config/boundless-common.toml` when
  the pack ships its own starter quests (every key, section and default:
  [references/config.md](references/config.md)).
- Reload with `/boundless reload` (operator). No restart needed.

## Reference files

Read as needed — don't load them all at once:

- [references/quest-json.md](references/quest-json.md) — questpack layout,
  pack.json, category / sub-category / quest schema, ordering, status model,
  **text style codes and their traps**, commands. Read before writing JSON.
- [references/objectives.md](references/objectives.md) — every completion
  target kind, what is detected vs consumed, alternatives. Read before
  writing objectives.
- [references/rewards.md](references/rewards.md) — the reward block, XP
  `count` pitfall, randomness (no weighted pools). Read before rewards.
- [references/authoring-guide.md](references/authoring-guide.md) — design
  rationale, reward selection, recipe graph, plan dir, checklist. Read when
  planning a book or reviewing balance.
- [references/packwiz.md](references/packwiz.md) — staging a packwiz pack,
  adding Boundless, config to ship, `.packwizignore`, `packwiz refresh`
  hand-off. Read when the target is a packwiz pack.
- [references/config.md](references/config.md) — every `boundless-common.toml`
  key with section, type and default, read from the mod's `Config.class`.
  Read before shipping or changing the config.

Scripts (each has `--help`):

- [scripts/discover.py](scripts/discover.py) — start here: `status` for the
  pack, Boundless presence and build (with the exact NeoForge add command when
  it is missing or a Fabric build), other quest mods installed alongside, live
  questpacks, plan, graph and JEI-export state; `mods`, `find`, `item`,
  `items`, `ids`, `docs` query the graph and the mod jars.
- [scripts/pack_graph.py](scripts/pack_graph.py) — graph builder: items,
  display names, recipe graph, tiers, per-mod palettes, loot, and a
  `boundless` section (mod jar/version, built-in quest IDs, LevelUp presence,
  entity / effect / biome / dimension / advancement / loot-table IDs, vanilla
  ones read from the vanilla client jar when it is in the Prism libraries,
  and `advancement_tree`: each advancement's parent, title, icon, frame,
  triggers and criterion items).
  Recipes come from a JEI export (`quests/.work/<pack>/jei_export`, made by
  `mcdev export-recipes --pack <id>`; `source: "jei"`, adds
  `fluids`, `machines`, `world_sources`, `categories`, `progression_tier`,
  `progression_gate`) or, with `--offline`/no export, from the jar scan
  (`source: "jar"`, `partial: true`). Stages packwiz packs first. Items of
  mods the JEI export predates are added from their jars and listed under
  `jar_only_items`: the IDs are real, their recipes and tiers are unknown
  (`validate.py` warns instead of erroring; re-export to verify).
  `graph_model.py`, `graph_metrics.py`, `jar_source.py`, `jei_source.py`,
  `packwiz_resolve.py`, `palette.py`, `discover_common.py`,
  `pack_graph_common.py`, `zz_recipe_dump.js` and the test fixture
  `tests/fixtures/jei_export_min/` are byte-identical to the qg-questlog
  skill's (the Questlog-schema code in `jar_source.py` is unused here). When
  both skills are installed, make any change to them in both. `pack_graph.py`,
  `discover.py`, `validate.py`, `render_book.py`,
  `build_plan.py`, `tree_layout.py`, `boundless_install.py` and
  `boundless_book.py` are Boundless's own.
- [scripts/palette.py](scripts/palette.py) — one mod's tier-sorted reward
  palette (`--list` for namespaces).
- [scripts/validate.py](scripts/validate.py) — loads questpacks exactly like
  the mod (`boundless_book.py`), checks structure, IDs, dependencies,
  reachability, category locks, style-code traps, and runs the mechanical
  reward audit; `--check-ids` for a fast draft-time item check.
- [scripts/build_plan.py](scripts/build_plan.py) — writes a whole plan dir
  from one compact JSON spec (numbered files, zero-padded sub-categories,
  `pack.json`, `status` keys); `--example` prints a starter spec. Refuses to
  overwrite files edited since its last build unless `--force`.
- [scripts/tree_layout.py](scripts/tree_layout.py) — turns categories into
  quest trees in place: `tree_x`/`tree_y` from the dependency graph (left to
  right, one labelled band per sub-category, at most `--max-rows` per column),
  `tree_origin`, `"layout": "tree"`. `--dry-run` first; `--keep` keeps
  hand-placed nodes. Also importable (`tree_layout.apply(plan_dir)`) from a
  plan generator.
- [scripts/render_book.py](scripts/render_book.py) — HTML preview of a plan
  dir or live questpacks (tabs, groups, coloured text, tree maps, status);
  `--summary` writes the one-line-per-quest sign-off list
  (`plan_summary.md`), `--diff <dir or git ref>` lists what changed since the
  signed-off version (`plan_diff.md`).
- [scripts/boundless_book.py](scripts/boundless_book.py) — shared loader and
  runtime model; import it for ad-hoc analysis instead of re-parsing JSON.
- Tests: `python3 -B -I -m unittest discover -s <skill>/scripts/tests`
  (`<skill>` = this skill's folder; run after changing any script; the shared
  graph modules are tested more fully by the qg-questlog skill's suite).

FTB Quests books: Boundless has its own in-game importer (editor → import,
reads `config/ftbquests/quests`). Run it in game, then copy the generated
questpack into the plan dir, read every quest's `import_warnings`, and
validate as usual. There is no offline converter in this skill.

## Authoring workflow

0. **Discover before asking anything.** Run
   `scripts/discover.py status <pack dir>`. It reports the pack, whether
   Boundless is installed and is the NeoForge build (if not, it prints the
   exact `packwiz modrinth add --project-id … --version-id …` command: run it
   with the user's OK; plain `packwiz modrinth add boundless-quests` picks the
   Fabric build), other quest mods installed alongside (ask whether both books
   should ship), the built-in-pack setting, live questpacks and plan
   (categories, objective and reward kinds, `status` counts), KubeJS warnings,
   whether the graph is `FRESH`, `STALE`, `MISSING` or `UNKNOWN`, and the JEI
   export state. If the graph is not fresh, rebuild it in this order:

   1. **JEI export first** (made in game by the `questgen_export` dev mod; the
      `mcdev` skill builds and runs it, otherwise skip to step 2 with the
      offline jar scan). `mcdev export-recipes --pack <id>
      --check` (no launch; exit 0 fresh, 1 stale, 3 missing). If the export is
      stale or missing, **ask the user before running** `mcdev
      export-recipes --pack <id>`: it launches their real game (a dev
      instance, joins the `questgen` world, quits itself when done). NeoForge
      1.21.1 packs only.
   2. `scripts/pack_graph.py` with the command `discover.py status` prints (no
      game launch): it picks up `quests/.work/<id>/jei_export` and builds a
      `source: "jei"` graph, which shows recipes as the game does (KubeJS,
      datapacks and overrides included).
   3. **Fallback** `pack_graph.py --offline` (CI, non-NeoForge pack, user says
      no game): jar scan, `source: "jar"`, `partial: true`: no KubeJS or
      dynamic recipes, no fluids/machines/world sources/progression gates, and
      tiers are craft depth only. Treat tier and "how to obtain" claims as
      unverified.

   If the graph is fresh, don't rescan. Use `progression_tier` (not `tiers`)
   for tier windows when it exists.

   Query the graph instead of reading it or its `.mods.md` sidecar. Before
   describing how a mechanic works, read what the mod says about it with
   `discover.py docs` instead of writing from memory:

   | Question | Command |
   |----------|---------|
   | Which mods matter? | `discover.py mods <graph>` |
   | What does one mod add? | `discover.py mods <graph> <modid>` |
   | What is this item's ID? | `discover.py find <graph> <words>` |
   | How is it obtained and used? | `discover.py item <graph> <id>` |
   | Every item of one mod (decor variants folded) | `discover.py items <graph> <ns> [--filter w] [--all]` |
   | Valid entity / effect / biome / dimension / advancement / loot-table IDs | `discover.py ids <graph> <kind> [--ns m] [--filter w]` |
   | A mod's intended order (its advancement tree, with item tiers) | `discover.py adv <graph> [ns] [--filter w] [--all]` |
   | What the mod itself says (Ponder scenes, tooltips, guidebooks) | `discover.py docs <graph> <ns> [--grep w] [--page p]` |
   | Reward candidates by tier | `palette.py <graph> <modid> [max_tier]` |
   | Existing quests in a category | `discover.py status <pack> --category <id>` |

   A `PARTIAL` graph or a missing recipe dump means incomplete results: say
   so. Every reward comes from this inventory; fall back to vanilla only when
   a mod's content can't be found, and say so. Wrong item IDs are skipped at
   claim time with nothing shown in the book. `minecraft:` entity, effect,
   biome, dimension, advancement and loot-table IDs are verified from the
   vanilla client jar when the scan finds it (`--vanilla-jar` to point at one);
   otherwise pass a `--vanilla-dir` holding `assets/minecraft/lang/en_us.json`
   and `data/minecraft/`. A JEI graph already lists vanilla items.

1. **Ask once, if needed.** Resume an unfinished plan (non-final `status`
   values) without an interview; also skip when auditing/fixing or when told
   not to ask. Otherwise one ask-user call, at most 3 questions, each with a
   recommended default from discovery plus a "use the defaults" choice:

   - **Scope**: which mods / categories; new or extending (default: the mods
     the request names, else the top ones from `mods`).
   - **Layout**: list with sub-categories, or tree (default: list for
     tutorials and large mods, mirror existing categories otherwise). A tree
     does not show sub-categories; `tree_layout.py` turns them into labelled
     bands.
   - **Built-in vanilla pack**: keep or disable (default: disable when the
     plan has its own starter category).
   - **Depth**: skeleton or fully written (default: fully written).
   - **Rewards**: lean, standard or generous; auto-claim on? (default:
     standard, mod-sourced items, manual claim).

   State the defaults you assumed and carry the answers forward.

2. **Plan before writing.** List the mods and features on the critical path,
   split the game into stages, and note every place a player needs outside
   knowledge: each gets a quest that explains it. For each content mod, read
   its advancement tree (`discover.py adv <graph> <ns>`): it is the author's
   intended order. Follow it unless the recipe tiers say otherwise. Where a
   step's tier is lower than the step before it, reorder or regroup those
   quests and say why in the plan.
3. **Create categories** — one per mod or stage, each with `id`, `name`,
   `icon`, `order`; add sub-category files for big list categories.
4. **Build the skeleton in the plan dir** (`quests/boundless/<id>/`): a
   `boundless/pack.json`, category and sub-category files, then each
   category's entry quests (no `dependencies`, visible) and its spine, with
   numbered file names. Link milestones with `dependencies` (quest ids; all
   must be claimed). Stub `completion`/`reward` at this stage. For a book of
   more than a few dozen quests, write one spec and generate the files with
   `build_plan.py <spec> quests/boundless/<id>` (keep the spec in
   `quests/.work/<id>/boundless/plan_spec.json`), then edit the spec, not the
   files, and rebuild.
5. **Get sign-off before bulk writes.** When replacing a category or writing
   more than a handful of quests, render the plan
   (`scripts/render_book.py quests/boundless/<id>` →
   `quests/.work/<id>/boundless/plan_preview.html`), show the user that path
   plus the one-line-per-quest summary from `render_book.py
   quests/boundless/<id> --summary` (name, objective, headline reward, file
   number, dependencies) via your ask-user tool with approve/adjust. Small
   additions can skip this. Keep a copy of the signed-off plan (or note its
   git commit) for the deviation report.
6. **Fill in objectives and rewards** per the references. Prefer detectable
   objectives (`collect`, `achieve`, `dimension`); make consumption explicit
   (`submit`). Never leave a quest without targets unless it is a deliberate
   `check` read quest. Plan rewards from `palette.py`, and check IDs with
   `validate.py <graph> --check-ids <files-or-dirs>` (exit 1: unknown ID;
   exit 3: some `minecraft:` IDs unverified — check another way or tell the
   user). Keep the plan dir as the source of truth; update `status` in place.
7. **Validate**: `scripts/validate.py quests/boundless/<id>
   quests/.work/<id>/boundless/quest_graph.json` (and the pack after
   promotion: `validate.py <pack> <graph>`). Fix every error and re-run
   until it exits 0. Treat warnings as information: fix what they point at or
   state why the design stands. **Report deviations from the signed-off
   plan** (changed dependencies, rewards, objectives) in the handoff,
   listed by `render_book.py quests/boundless/<id> --diff <signed-off dir or
   commit>`, and re-confirm before changing gating semantics.
8. **Promote and test**: replace `<pack>/config/boundless/questpacks/<id>/`
   with the plan (clear it, then copy, as above), add/adjust
   `config/boundless-common.toml` if agreed, and tell the user to run
   `packwiz refresh` in the pack folder. In game: `/boundless reload`, then
   `/boundless complete|redeem|reset <id>` to walk the book; playtest a fresh
   survival world for pacing. Launch the game only when the user asks (with
   the `mcdev` skill, if installed: `mcdev up --pack <id>`); `/boundless` commands need `run_command`, which is off by
   default, so give the user the commands to type.

## Design rules that matter most

- **Every quest reachable, every category starts visibly.** At least one quest
  per category with no dependencies; no cycles; no dependency on an unknown or
  built-in-pack id; a category `dependency` must point *outside* its tab.
- **Dependencies mean claimed.** With auto-claim off, players must press Claim
  to progress — say so in the first quest, or enable `auto_complete` on
  tutorial categories.
- **Optional is rejectable.** Never make a required quest depend on an
  optional one; use `incompatible_dependencies` only for explicit forks.
- **Parallel paths exist.** Several lines at once; one line never gates all
  others.
- **Don't quest every crafting step.** Quest useful end items; merge
  near-identical goals with `acceptedItems` or a `#tag`.
- **No empty milestone quests.** "Go to the Nether" is a `dimension` target,
  not a quest without objectives.
- **Rewards always exist and are worth wanting.** Draw from the quest's mod
  first (Create quests pay cogwheels and shafts), scale with effort (early 3–8
  starter items or ~100 XP points, mid 10–20 components or 250–500, late
  premium items, finale one unique), keep amounts consistent within a
  category, reward what the player just earned the use of.
- **Audit cumulative rewards** and run the mechanical pass (related
  namespaces, ~1 capability item per 2–3 rewards, palette window sliding with
  depth, junk blacklist) — `validate.py` does the mechanical part.
- **Know the reward pitfalls**: top-level `reward.count` is the XP amount and
  needs `reward.exp`; tags are not valid reward items; `acceptedItems` rolls
  each unit uniformly; there are no weighted pools (use loot tables).
- **Write for newcomers, and mind the style codes.** Every quest gets a
  description that explains the why. `/` + `w r g b y o a p x l i e h` and (in
  descriptions) `&` + a format letter are style codes: never write `and/or`,
  `km/h`, `R&D`, or `/command`.
- **Prefer files for bulk work**, but know the in-game editor (operators)
  writes the same files and drops unknown keys like `status`; copy edits back
  into the plan before the next bulk write.

## Quick quality checklist

- [ ] Boundless installed (`side = both`, not optional); built-in vanilla pack
      deliberately on or off in `config/boundless-common.toml`.
- [ ] Every JSON parses; categories and sub-categories have `id`; quest ids
      unique, `[a-z0-9_]`, not colliding with the built-in pack.
- [ ] Every quest has a `category` with a category file; sub-categories exist.
- [ ] Every quest reachable; each category has an entry quest; no cycles.
- [ ] Files numbered so lists read in progression order.
- [ ] Every quest has objectives (or is a deliberate `check` quest), a
      description, and rewards; consumed objectives are explained.
- [ ] Reward IDs verified against the graph; no tag rewards; XP uses
      `exp` + `count`; mod-sourced, tier-appropriate, no junk.
- [ ] No accidental style codes in text (`validate.py` clean).
- [ ] Plan statuses updated; runtime folders not shipped; `packwiz refresh`
      handed to the user.
- [ ] Tested with `/boundless reload` + complete/redeem/reset on a fresh world.
