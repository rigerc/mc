---
name: qg-questlog
description: >-
  Author, edit, balance, and debug quest books for the Questlog Minecraft mod
  (Infernal Studios) — JSON quest and chapter definitions in config/questlog/,
  objectives, prerequisites, rewards, and quest-line structure. Use this skill
  whenever the user mentions Questlog, quest books, quest packs,
  config/questlog, quest objectives, quest rewards, quest chapters, asks to
  create/fix/balance a Minecraft questline, or wants to convert or port an
  FTB Quests book — even if they never say "Questlog" by name and even if the
  mod source isn't present.
---

# Questlog quest authoring

Questlog is a list-based quest log mod. A **chapter** holds **quests**; each quest
has **prerequisites** (what must be true before it appears and starts tracking),
**objectives** (what the player must do), optional **failure conditions**, and
**rewards**. Everything is defined as plain JSON files on disk — there is no
scripting layer, and quest files must not contain scripts. Progress on a player
is stored separately, so editing definitions is safe and hot-reloadable.

The quest book's first job is to **teach the pack's progression and introduce its
mods**; lore and challenge come second. Keep that framing in every decision.

## Where things live

| Item | Location | ID |
|------|----------|----|
| Quest | `<config>/questlog/quests/*.json` (subfolders allowed) | `questlog:<relative path without .json>` |
| Chapter | `<config>/questlog/chapters/*.json` | `questlog:<relative path without .json>` |

- `<config>` is the game's `config/` directory (server-side in multiplayer; the
  server loads the files and syncs them to clients).
- **For a packwiz pack `<config>` is `<pack>/config`**, where `<pack>` is the
  pack folder (the one holding `pack.toml`; in a multi-pack repo usually
  `packs/<id>/`): save quests to `<pack>/config/questlog/quests/<chapter>/<id>.json`
  and chapters to `<pack>/config/questlog/chapters/<id>.json`. Ask which pack if
  it is unclear.
- **Default layout for plans, progress and scratch output** (at the project
  root, never inside a pack folder; `<id>` is the pack id, its folder name). If
  the project's own instructions (`CLAUDE.md`, `AGENTS.md`) name other paths,
  use those:

  | What | Path | Git |
  |------|------|-----|
  | Approved plan + progress, real Questlog JSON | `quests/questlog/<id>/` (`chapters/*.json`, `quests/<chapter>/*.json`) | committed |
  | Quest graph, `.mods.md`, HTML previews, validator reports | `quests/.work/<id>/` | ignored |
  | Staged packwiz instance | `quests/.work/<id>/stage/` | ignored |

  The plan dir has exactly the same shape as a live book — real chapter and
  quest JSON, file paths are the IDs — so promoting it is a plain copy into
  `<pack>/config/questlog/`, with no schema translation. Mark progress with an
  extra `"status"` key on the chapter and on each quest: `planned` → `written`
  → `validated` → `tested` (the game ignores unknown keys; `render_book.py`
  shows them as badges and `validate.py` only warns on values outside that
  set). Always pass explicit paths — `pack_graph.py <pack dir> -o
  quests/.work/<id>/quest_graph.json --stage quests/.work/<id>/stage`,
  `render_book.py quests/questlog/<id>/ -o quests/.work/<id>/plan_preview.html` —
  instead of the defaults (`~/.cache/questgen/...`).
- A quest's `chapter` field accepts `"main"` / `"questlog:main"` or any chapter
  file's path (e.g. `"create"` → `questlog:create`).
- A `config/questlog/chapters/main.json` chapter is auto-created if missing and
  is the default chapter. The file name is the quest/chapter ID — changing a
  file name changes the ID and silently breaks `quest_complete` references to it.
- After editing files, they reload via the in-game editor's save or `/questlog
  reload` (alias `/ql`). No game restart needed.

## Reference files

Read these as needed — don't load all of them at once:

- [references/quest-json.md](references/quest-json.md) — quest + chapter JSON
  schema, rich text, UI options. Read when writing or reviewing quest JSON.
- [references/objectives.md](references/objectives.md) — every objective type
  and its fields. Read before writing objectives.
- [references/rewards.md](references/rewards.md) — every reward type, choice vs
  random pools, weight math. Read before writing rewards.
- [references/authoring-guide.md](references/authoring-guide.md) — design
  rationale, reward selection, recipe-graph details, full checklist. Read when
  planning a book or reviewing balance.
- [references/packwiz.md](references/packwiz.md) — staging a packwiz pack
  (`pack.toml`, no jars) for the scanner; side/optional mods; `packwiz refresh`
  hand-off. Read when the target is a packwiz pack.

Scripts (run each with `--help` for flags):

- [scripts/discover.py](scripts/discover.py) — start here: `status` for the
  pack, book, plan and graph state; `mods`, `find`, `item` to query the graph.
- [scripts/pack_graph.py](scripts/pack_graph.py) — graph builder: item
  inventory, display names, recipe graph, tiers, per-mod palettes, loot,
  the Questlog mod's real schema (`questlog_schema`, read from its jar), plus
  a `<graph>.mods.md` mod-context sidecar. Stages packwiz packs first.
  Recipes come from a JEI export (`quests/.work/<pack>/jei_export`, made by
  `mcdev export-recipes --pack <id>`; `source: "jei"`, adds
  `fluids`, `machines`, `world_sources`, `categories`, `info`) or, with
  `--offline`/no export, from the jar scan (`source: "jar"`, `partial: true`).
  `discover.py status` reports the export FRESH/STALE/MISSING. Modules:
  `jei_source.py`, `jar_source.py`, `graph_model.py`; `graph_metrics.py`
  reports quality metrics; tests: `python3 -B -I -m unittest discover -s
  <skill>/scripts/tests` (`<skill>` = this skill's folder).
- [scripts/palette.py](scripts/palette.py) — one mod's tier-sorted reward
  palette from the graph (`--list` for namespaces).
- [scripts/validate.py](scripts/validate.py) — structure, references,
  reachability, schema cross-check and the mechanical reward audit;
  `--check-ids` for a fast draft-time item-ID check.
- [scripts/render_book.py](scripts/render_book.py) — HTML preview of a plan
  dir (real Questlog JSON, with `status` badges) or of a written book.
- [scripts/ftbq_convert.py](scripts/ftbq_convert.py) — converts an FTB Quests
  (SNBT) book to Questlog JSON; check its `--report` for what it dropped or
  approximated, then validate as usual.

## Authoring workflow

0. **Discover before asking anything.** Run
   `scripts/discover.py status <pack dir>`. It reports the pack type, the live
   book and plan (chapters, sort ranges, description length, objective and
   reward types, `status` counts), KubeJS warnings, and whether the graph is
   `FRESH`, `STALE`, `MISSING` or `UNKNOWN`, and the JEI export state. If the
   graph is not fresh, rebuild it in this order:

   1. **JEI export first** (made in game by the `questgen_export` dev mod; the
      `mcdev` skill builds and runs it, otherwise skip to step 2 with the
      offline jar scan). `mcdev export-recipes --pack <id>
      --check` (no launch; exit 0 fresh, 1 stale, 3 missing). If the export is
      stale or missing, **ask the user before running** `mcdev
      export-recipes --pack <id>`: it launches their real game (a dev
      instance, joins the `questgen` world, quits itself when done). NeoForge
      1.21.1 packs only.
   2. `scripts/pack_graph.py` (no game launch): it picks up
      `quests/.work/<id>/jei_export` by itself and builds a `source: "jei"`
      graph, which shows recipes as the game does (KubeJS, datapacks and
      overrides included). The exact command is printed by `discover.py status`.
   3. **Fallback** `pack_graph.py --offline` (CI, non-NeoForge pack, user says
      no game): jar scan, `source: "jar"`, `partial: true`. Partial means no
      KubeJS or dynamic recipes, no fluids/machines/world sources/progression
      gates, and tiers are craft depth only: treat tier and "how to obtain"
      claims as unverified.

   If the graph is fresh, don't rescan. Use `progression_tier` (not `tiers`)
   for tier windows when it exists. Ask which pack first only if you can't tell.

   Query the graph instead of reading it or its `.mods.md` sidecar, which are
   large:

   | Question | Command |
   |----------|---------|
   | Which mods matter? | `discover.py mods <graph>` |
   | What does one mod add? | `discover.py mods <graph> <modid>` |
   | What is this item's ID? | `discover.py find <graph> <words>` |
   | How is it obtained and used? | `discover.py item <graph> <id>` |
   | Reward candidates by tier | `palette.py <graph> <modid> [max_tier]` |
   | Existing quests in a chapter | `discover.py status <pack> --chapter <name>` |

   A `PARTIAL` graph or a missing recipe dump means results are incomplete:
   say so, and see references/packwiz.md or the authoring guide's "Building
   the recipe graph". Every reward must come from this inventory; fall back to
   vanilla only if a mod's content can't be found, and say so. Wrong IDs fail
   silently at claim time. To check `minecraft:` IDs, scan with a
   `--vanilla-dir` that holds `assets/minecraft/lang/en_us.json`.

1. **Ask once, if needed.** If `status` shows a plan with unfinished `status`
   values and the request is to continue it, resume from those statuses with no
   interview. Also skip when auditing or fixing files, or when the user said
   not to ask. Otherwise make a single ask-user call with at most 3 questions,
   only those that discovery and the request leave open, each with a
   recommended default based on what you found, plus a "use the defaults"
   choice:

   - **Scope**: which mods or chapters; new or extending (default: the mods
     the request names, else the top ones from `mods`).
   - **Target**: live `config/questlog/` or a scratch folder (default: live if
     the book exists or the target is a pack folder, else scratch).
   - **Depth**: skeleton or fully written (default: fully written).
   - **Rewards**: lean, standard or generous; XP only? (default: standard,
     mod-sourced items).
   - **Style**: only if existing chapters disagree (default: mirror them).
   - **Broken quests**: fix or report (default: report and offer).

   State the defaults you assumed. Carry the answers forward: scope → chapter
   list (step 3), style → sort_order and field conventions (step 4), depth →
   how much step 6 writes, rewards → the reward multiplier, target → where
   files go.

2. **Plan before writing.** Use `mods` and `item` to list the mods and features
   on the critical path, split the game into stages (early: hand tools, starter
   food; mid: machines/magic, nether, automation; late: high-tier crafts,
   bosses), and note every place a player would need outside knowledge: each
   one gets a quest that explains it.
3. **Create chapters** — one per mod or progression stage is the usual split.
   Every chapter file needs a `name` and `icon`.
4. **Build the skeleton in the plan dir**: for each chapter, a real chapter
   JSON (`quests/questlog/<id>/chapters/<chapter>.json`) and one or more entry
   quests plus their milestone chains as real quest JSON
   (`quests/questlog/<id>/quests/<chapter>/<quest>.json`). Every chapter's first
   quest or parallel entry quests must be immediately visible: set
   `"hidden": false` and `"prerequisites": []`. Do not gate a chapter's entry
   quests on another quest or chapter, and do not hide the chapter tab itself.
   Link later milestones with
   `questlog:quest_complete` in `prerequisites` (prerequisites is a list of
   *objective* objects, not quest ID strings). Leave `objectives`/`rewards`
   simple stubs at this stage.
5. **Get sign-off before bulk writes.** When replacing an existing chapter or
   writing more than a handful of quests into a live book, show the plan
   first and get approval before touching files: one line per quest (title,
   objective, headline reward, sort_order, prerequisite chain), presented
   via your ask-user tool with an approve/adjust choice. Render the plan as
   a pretty HTML preview with `scripts/render_book.py quests/questlog/<id>/` (a
   plan dir renders exactly like a book; without `-o` it writes
   `quests/.work/<id>/plan_preview.html`) and show that file/path to the user
   alongside the text summary so they can review the full book at a glance.
   Adjust and re-show if the user redirects structurally. Small additions to an
   existing chapter can skip this.
6. **Fill in objectives and rewards** per the references. Prefer existing,
   testable objectives; never leave a quest with zero objectives (it completes
   instantly) unless it's an intentional lore/read-only entry. Plan rewards
   from the graph's per-mod palettes (use `scripts/palette.py` to print one
   compactly), and verify every item ID with
   `validate.py <graph> --check-ids <files-or-dirs>` before moving on (exit 1:
   unknown ID; exit 3: some `minecraft:` IDs could not be verified, so check
   them another way or tell the user). **Keep the approved plan on disk as real Questlog JSON**
   (`quests/questlog/<id>/chapters/<chapter>.json` +
   `quests/questlog/<id>/quests/<chapter>/<quest>.json`) and generate the live
   files from it — it is the source of truth for the bulk write and for
   phase-2 resumption, and it makes any deviation from the signed-off plan
   diffable. Update each quest's and chapter's `status` in place as it
   advances, and promote approved work by copying those files into
   `<pack>/config/questlog/` unchanged (see "Where things live").
7. **Validate**: run the bundled `scripts/validate.py` on the pack — or on
   the plan dir, which has the same `chapters/` + `quests/` layout and gets the
   same checks — passing the quest graph from step 0. It checks structure,
   field types, reference resolution, reachability (AND semantics; reports
   prerequisite cycles with their path), chapter files, duplicate
   sort_orders, and runs the mechanical reward audit (namespace match, junk
   blacklist, inventory existence, interleave share, and a tier-window check
   that warns when a reward's known tier is at least 4 above the highest tier
   reachable from the quest's own objectives or its prerequisites; unknown
   tiers and loot-only rewards are skipped). Fix everything it
   reports and re-run until it exits clean. Chapters entered via another
   chapter's `quest_complete` chain are legitimate — only unreachable quests
   error.
   Details: the authoring guide's "Building the recipe graph" and the
   validator's own help. **Report deviations from the signed-off plan**: if
   validation forced changes to gating semantics, rewards, or objectives,
   list each delta in the handoff (and re-confirm with the user before
   changing gate semantics) — "0 errors" alone hides what the user approved
   vs. got.
8. **Test in game**: `/ql reload`, then `/ql open`, `/ql trigger <quest>`,
   `/ql progress complete <quest>`, `/ql progress reset all` to walk the book.
   Optionally render a visual review with `scripts/render_book.py <config-dir>`
   (or the plan dir before promotion) before handing off. Also playtest from a
   fresh world for pacing. Launch the game only when the user asks (with the
   `mcdev` skill, if installed: `mcdev up --pack <id>`) — it opens their real game. The `/ql` commands need
   `run_command`, which the dev instance leaves off by default, so hand the
   user the exact commands to type rather than running them yourself.

## Design rules that matter most

These compress the failure modes seen in real quest packs. The full rationale
is in the authoring guide.

- **Every quest reachable, every chapter starts visibly.** Each chapter needs
  at least one immediately visible entry quest (`hidden: false`,
  `prerequisites: []`), and its chapter tab must not be hidden. Never gate the
  first quest or parallel entry quests on another quest or chapter. Later
  quests can reveal progressively. Questlog quests unlock only when *all*
  prerequisites complete; an `or` prerequisite means "any one of these". Avoid
  cycles and dead ends.
- **Parallel paths exist.** Let several lines run at once; don't let one line
  gate all the others. Use `include_in_main` sparingly so the default chapter
  doesn't become a wall of everything.
- **Don't quest every crafting step.** Quest the useful end items, not wood →
  planks → sticks. Merge near-identical goals into one objective with `or`.
- **No end-marker quests.** A quest that only says "now go to the Nether" adds
  nothing — make the visit itself the task (`visit_dimension`) or fold it into
  the next real quest.
- **Rewards always exist and are worth wanting.** Draw rewards from the
  pack's mods first — the Create quest gives cogwheels and shafts, not iron
  ingots; vanilla is a fallback for when pack content isn't known. Scale with
  effort: early quests reward that mod's starter items (3–8, or ~100 XP); mid
  quests its components and machines in bulk (10–20, or 250–500 XP); late
  quests its premium items; the book's finale gets one unique from the
  flagship mod. Keep amounts consistent within a chapter, reward what the
  player just earned the use of, and chain rewards into later requirements.
- **Audit cumulative rewards.** Walk the book in order; if the sum of rewards at
  a milestone hands the player something they couldn't legitimately have yet
  (dragon egg, ender chest, late-game gear), the balance is broken.
- **Run the mechanical reward pass.** After choosing rewards, check: each
  reward uses the objective mod's namespace or a related content namespace
  from that mod's metadata; vanilla and parent-mod support rewards are fine
  when they serve the quest; capability items
  (machines, tools, trinkets) are interleaved with materials (~1 in 3, not
  every quest; `validate.py` checks mixed chapters with enough item rewards
  and notes small or single-category samples); the
  mod's palette is tier-sorted with the reachable window
  sliding deeper as the chapter progresses; and item IDs avoid the junk
  blacklist (color variants, discs, spawn eggs, statues, seasonal/creative
  items). Details in the authoring guide's "Selecting rewards mechanically".
  A warning is information, not an instruction: fix what it points at, or
  state why the design stands — never strip approved rewards just to silence
  an audit.
- **Random pools: relevant items only, zero `empty_weight` by default.** An
  entry's chance is its weight ÷ (all entry weights + `empty_weight`), so
  `empty_weight` equal to a *single* entry's weight is only a 50% chance of
  nothing when that pool has one entry; in a larger pool the "nothing" outcome
  becomes the most likely roll once `empty_weight` reaches the heaviest entry's
  weight. Keep `empty_weight` at 0 unless a disappointing roll is intended.
  Document the odds from the weights (see the rewards reference).
- **Write for newcomers.** Lead with the task and the *why*; give a description
  to every quest; avoid manual line breaks; use quest links
  (`[text](quest:quest_id)`) for "see also" notes instead of repeating text.
- **Reveal gradually.** Use prerequisites to keep later quests hidden until
  earlier ones are visible/completed, so new players aren't overwhelmed.
- **Prefer files, not the in-game editor, for bulk work** — but know the editor
  exists (permission level 2) and writes to the same files. Never put scripts
  or code in quest JSON; if something needs dynamic behavior, use a
  `questlog:command` reward deliberately and sparingly, or restructure the
  quest into pure objectives.

## Quick quality checklist

- [ ] Every JSON file parses; every quest has a unique, meaningful file name.
- [ ] Plan files are valid Questlog JSON (same schema as the live book), with
      `status` values from `planned`/`written`/`validated`/`tested`.
- [ ] Every quest is reachable; every chapter tab is visible and has one or
      more immediately visible entry quests (`hidden: false`,
      `prerequisites: []`).
- [ ] No prerequisite cycles; no unreachable or permanently-locked quests.
- [ ] Quests with no objectives are intentional (lore/read quests).
- [ ] Rewards match the player's stage at that milestone; sums audited.
- [ ] Rewards come from the pack's mods at the player's current tier
      (vanilla only as fallback); no junk or filler items.
- [ ] Every reward ID verified against a real inventory source (KubeJS
      `registries/item.json` export, recipes, or lang files).
- [ ] Mechanical reward pass done: related reward namespaces,
      capability/material interleave, depth-scaled palette window, junk blacklist.
- [ ] Random pools are themed, weights documented, `empty_weight` justified.
- [ ] Every quest has a description explaining the why, not just the what.
- [ ] Tested with `/ql reload` + trigger/complete/reset on a fresh world.
