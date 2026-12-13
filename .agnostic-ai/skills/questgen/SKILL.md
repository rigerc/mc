---
name: questgen
description: >-
  Author, edit, balance, and debug quest books for the Questlog Minecraft mod
  (Infernal Studios) — JSON quest and chapter definitions in config/questlog/,
  objectives, prerequisites, rewards, and quest-line structure. Use this skill
  whenever the user mentions Questlog, quest books, quest packs, quests.json,
  config/questlog, quest objectives, quest rewards, quest chapters, or asks to
  create/fix/balance a Minecraft questline — even if they never say "Questlog"
  by name and even if the mod source isn't present.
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
- **In this repo `<config>` is `<pack>/config`**, where `<pack>` is `packwiz` (the
  primary pack) or `packs/<id>`: save quests to
  `<pack>/config/questlog/quests/<chapter>/<id>.json` and chapters to
  `<pack>/config/questlog/chapters/<id>.json`. Ask which pack if it is unclear.
- **In this repo plans, progress and scratch output have fixed homes** (all at
  the repo root, never inside a pack folder; `<id>` below is the pack id, `packwiz`
  or the `packs/` folder name):

  | What | Path | Git |
  |------|------|-----|
  | Approved plan + progress, one file per chapter | `quests/plans/<id>/<chapter>.json` | committed |
  | Quest graph, `.mods.md`, HTML previews, validator reports | `quests/.work/<id>/` | ignored |
  | Staged packwiz instance | `quests/.work/<id>/stage/` | ignored |

  Mark progress in the plan JSON with a `"status"` on the chapter and on each
  quest: `planned` → `written` → `validated` → `tested` (extra keys are ignored
  by `render_book.py`). Always pass explicit paths — `pack_graph.py <pack dir> -o
  quests/.work/<id>/quest_graph.json --stage quests/.work/<id>/stage`, `render_book.py
  <plan> -o quests/.work/<id>/<chapter>_plan.html` — instead of the defaults
  (`~/.cache/questgen/...`).
- A quest's `chapter` field accepts `"main"` / `"questlog:main"` or any chapter
  file's path (e.g. `"create"` → `questlog:create`).
- A `config/questlog/chapters/main.json` chapter is auto-created if missing and
  is the default chapter. The file name is the quest/chapter ID — changing a
  file name changes the ID and silently breaks `quest_complete` references to it.
- After editing files, they reload via the in-game editor's save or `/questlog
  reload` (alias `/ql`). No game restart needed.

## Reference files

Read these as needed — don't load all of them at once:

- [references/quest-json.md](references/quest-json.md) — full quest + chapter
  JSON schema: title/description, icons, rich text links, UI/palette options,
  hidden/toast flags. Read when writing or reviewing any quest JSON.
- [references/objectives.md](references/objectives.md) — every objective type
  and its fields (`item_obtain`, `entity_kill`, `visit_*`, logic `and`/`or`/`not`,
  `advancement`, `stat`, `quest_complete`, …). Read before writing objectives.
- [references/rewards.md](references/rewards.md) — every reward type, choice vs
  random pools with the weight math, `auto_claim`. Read before writing rewards.
- [references/authoring-guide.md](references/authoring-guide.md) — deeper design
  guidance: reward balancing, random pools, chapter structure, quality checklist.
  Read when planning a book or reviewing balance.
- [scripts/pack_graph.py](scripts/pack_graph.py) — bundled offline pack
  scanner (vendored from mckg-build, MIT). Run it against the pack's `mods/`
  folder during workflow step 4; it outputs the item inventory, display
  names, tag-resolved recipe graph, tiers, per-mod reward palettes, loot
  obtainability, and per-mod metadata (description/authors/links/deps,
  recipe stats, questline complexity) as one JSON. By default it also writes
  a compact agent-readable `<graph>.mods.md` mod-context sidecar next to the
  graph (content-mod scope) — read that file for mod descriptions and recipe
  profiles before planning chapters and writing quest copy. Use
  `--context-scope questline` when you want to focus on mods with meaningful
  progression/recipes; non-selected mods are collapsed with reasons. The
  graph is written next to the pack (`<target>/quest_graph.json`, or the
  mods folder's parent when the target is a `mods/` dir) — never into your
  CWD. If the instance has KubeJS scripts but no `--dump`, it prints a loud
  warning telling you how to produce one (details in the authoring guide).
  The graph's `questlog_schema` section carries the Questlog mod's real
  objective/reward schema read from its jar (registered type ids, field
  vocabulary, mod version); when the Questlog mod isn't in the pack it says
  so loudly — quest definitions won't load there.
- [references/packwiz.md](references/packwiz.md) — read when the target is a
  **packwiz pack** (has `pack.toml`, `mods/*.pw.toml`, no jars). `pack_graph.py`
  stages it into an instance first (`scripts/packwiz_resolve.py`; needs Java,
  the `packwiz` CLI and the installer jar), writes the graph into the stage dir
  — never into the pack — and flags side/optional mods and any mod CurseForge
  refused to serve (partial graph). After writing quests, hand the user
  `packwiz refresh` (don't run it or hand-edit `index.toml`).
- [scripts/palette.py](scripts/palette.py) — prints one mod's tier-sorted,
  display-named, junk-filtered item list from the quest graph (`--list`
  enumerates namespaces). Use it in workflow step 6 to plan rewards from a
  compact palette instead of scanning the full inventory.
- [scripts/validate.py](scripts/validate.py) — bundled validator + mechanical
  reward audit. Run it during workflow step 7 with the pack and the graph
  JSON; fix what it reports and re-run until clean. When the graph carries
  `questlog_schema`, it cross-checks book objective/reward types and field
  keys against the mod jar's actual schema, and errors if the Questlog mod
  is missing from the pack. While *writing* quests, use
  `--check-ids <file-or-dir>` for a fast draft-time check of item IDs
  against the graph inventory (exit 1 on any unknown ID).
- [scripts/ftbq_convert.py](scripts/ftbq_convert.py) — converts an FTB
  Quests (SNBT) book into Questlog JSON. Use it instead of hand-porting when
  a pack already ships FTB quests. `--fill-descriptions` generates text from
  mod tooltips/Ponder/recipes. `--overrides` layers hand-written polish keyed
  by FTB quest id. The conversion report lists everything dropped or
  approximated, so check it before handing off. Then run `validate.py` as
  usual.

## Authoring workflow

0. **Interview the user (optional).** Start step 0 by explicitly asking the
   user — via your ask-user tool (the `question` tool) — whether they want to
   be interviewed before you generate, e.g. "Want a quick interview first, or
   should I proceed with sensible defaults?" with a recommended default. Only
   skip this ask when the user has already declined ("don't ask", "just do
   it") or the task is auditing/fixing existing files rather than new
   authoring. If they decline, proceed on defaults and say what you assumed.
   If they accept, ask at most 3–5 from this catalog with the same tool —
   multiple-choice options with a recommended default, never a wall of
   free-form questions — and only the ones whose answers you can't infer:

   0. **Target kind** (only if unclear) — a packwiz pack (`pack.toml`) needs
      staging and a `packwiz refresh` hand-off; see references/packwiz.md.
   1. **Scope** — which mods/chapters this round; new book or extending an
      existing one? (default: the mod(s) the request names)
   2. **Target** — write into the named instance's `config/questlog/` or stage
      in a scratch folder for review? (default: write in if the pack already
      has `config/questlog/`, else stage; in this repo always write into
      `<pack>/config/questlog/` unless the user asks to stage)
   3. **Depth** — skeleton (chapters + chained milestones) or fully written?
      (default: fully written)
   4. **Rewards** — lean/standard/generous; any "XP only" preference?
      (default: standard, mod-sourced items)
   5. **Style** — mirror an existing chapter's conventions (sort_order ranges,
      description length, field aliases) or author fresh? (default: mirror
      when the pack already has quests)
   6. **Found problems** — if validation turns up broken quests, fix in place
      or report only? (default: report and offer)

   Whatever you didn't ask, proceed on the stated default and say what you
   assumed. Carry the answers into the steps below: scope → chapter list
   (step 2), style → sort_order ranges and field conventions (step 3), depth →
   how much step 5 writes, rewards → the lean/standard/generous multiplier,
   target → where files are written.

1. **Plan before writing.** List the mods/features on the critical path, split
   the game into stages (early: hand tools, starter food; mid: machines/magic,
   nether, automation; late: high-tier crafts, bosses), and note every place a
   player would need outside knowledge — each one gets a quest that explains it.
2. **Create chapters** — one per mod or progression stage is the usual split.
   Every chapter file needs a `name` and `icon`.
3. **Build the skeleton first**: for each chapter, the entry quest and its
   milestone chain. Link milestones with `questlog:quest_complete` in
   `prerequisites` (prerequisites is a list of *objective* objects, not quest
   ID strings). Leave `objectives`/`rewards` simple stubs at this stage.
4. **Inventory the pack's content and build the recipe graph** before writing
   rewards. Run the bundled `scripts/pack_graph.py` offline on the pack's
   `mods/` folder — it produces the item inventory, tag-resolved dependency
   graph, earliest-obtainable tiers, palettes, loot obtainability, and
   per-mod metadata (including recipe stats / questline complexity) in one
   JSON (no game launch; details and the optional KubeJS dump flow in the
   authoring guide's "Building the recipe graph").
   It also writes a `<graph>.mods.md` mod-context sidecar; read it to learn
   what each mod adds (descriptions, authors, links, recipe profile) so
   chapter intros and quest copy describe the mods accurately. Use
   `--context-scope questline` when planning progression chapters to focus on
   mods with meaningful recipe chains (default `content` still shows all
   questable-item mods). If a running instance is available, a KubeJS export
   (`/kubejs export` on 1.20.1, `/kubejs export debug` on 1.21+) adds the
   post-script item catalog to `local/kubejs/export/` — the existence check
   that catches script-added items. Every reward should come from this
   inventory; fall back to vanilla only if a mod's content can't be found,
   and say so. Verify every reward ID against the inventory — wrong IDs fail
   silently at claim time.
5. **Get sign-off before bulk writes.** When replacing an existing chapter or
   writing more than a handful of quests into a live book, show the plan
   first and get approval before touching files: one line per quest (title,
   objective, headline reward, sort_order, prerequisite chain), presented
   via your ask-user tool with an approve/adjust choice. Render the plan as
   a pretty HTML preview with `scripts/render_book.py <plan.json>` (and show
   the file/path to the user) alongside the text summary so they can review
   the full book at a glance. Adjust and re-show if the user redirects
   structurally. Small additions to an existing chapter can skip this.
6. **Fill in objectives and rewards** per the references. Prefer existing,
   testable objectives; never leave a quest with zero objectives (it completes
   instantly) unless it's an intentional lore/read-only entry. Plan rewards
   from the graph's per-mod palettes (use `scripts/palette.py` to print one
   compactly), and verify every item ID with `validate.py --check-ids`
   before moving on. **Keep the approved plan on disk as a JSON file** (one
   entry per quest: title, objective, headline reward, sort_order,
   prerequisites) and generate quest files from it — it is the source of
   truth for the bulk write and for phase-2 resumption, and it makes any
   deviation from the signed-off plan diffable. In this repo save it to
   `quests/plans/<id>/<chapter>.json` and update each quest's `status` as it
   advances (see "Where things live").
7. **Validate**: run the bundled `scripts/validate.py` on the pack (passing
   the quest graph from step 4) — it checks structure, field types, reference
   resolution, reachability, duplicate sort_orders, and runs the mechanical
   reward audit (namespace match, depth window, junk blacklist,
   inventory existence, interleave share). Fix everything it reports and
   re-run until it exits clean. Chapters entered via another chapter's
   `quest_complete` chain are legitimate — only unreachable quests error.
   Details: the authoring guide's "Building the recipe graph" and the
   validator's own help. **Report deviations from the signed-off plan**: if
   validation forced changes to gating semantics, rewards, or objectives,
   list each delta in the handoff (and re-confirm with the user before
   changing gate semantics) — "0 errors" alone hides what the user approved
   vs. got.
8. **Test in game**: `/ql reload`, then `/ql open`, `/ql trigger <quest>`,
   `/ql progress complete <quest>`, `/ql progress reset all` to walk the book.
   Optionally render a visual review with `scripts/render_book.py <config-dir>`
   before handing off. Also playtest from a fresh world for pacing. This step
   is for the user — hand over the exact commands rather than assuming the
   agent can launch the game.

## Design rules that matter most

These compress the failure modes seen in real quest packs. The full rationale
is in the authoring guide.

- **Every quest reachable, every chapter has an entry point.** Questlog quests
  unlock only when *all* prerequisites complete; an `or` prerequisite means "any
  one of these". Avoid cycles and dead ends (a locked chapter with no entry).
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
  reward's namespace matches its quest's objectives; capability items
  (machines, tools, trinkets) are interleaved with materials (~1 in 3, not
  every quest); the mod's palette is tier-sorted with the reachable window
  sliding deeper as the chapter progresses; and item IDs avoid the junk
  blacklist (color variants, discs, spawn eggs, statues, seasonal/creative
  items). Details in the authoring guide's "Selecting rewards mechanically".
  A warning is information, not an instruction: fix what it points at, or
  state why the design stands — never strip approved rewards just to silence
  an audit.
- **Random pools: relevant items only, zero `empty_weight`** (an empty weight
  equal to an entry's weight = 50% chance of nothing). Document the odds from
  the weights — chance = entry weight / total weight (see rewards reference).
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
- [ ] Every quest is reachable; every chapter has an entry quest.
- [ ] No prerequisite cycles; no unreachable or permanently-locked quests.
- [ ] Quests with no objectives are intentional (lore/read quests).
- [ ] Rewards match the player's stage at that milestone; sums audited.
- [ ] Rewards come from the pack's mods at the player's current tier
      (vanilla only as fallback); no junk or filler items.
- [ ] Every reward ID verified against a real inventory source (KubeJS
      `registries/item.json` export, recipes, or lang files).
- [ ] Mechanical reward pass done: namespace match, capability/material
      interleave, depth-scaled palette window, junk blacklist.
- [ ] Random pools are themed, weights documented, `empty_weight` justified.
- [ ] Every quest has a description explaining the why, not just the what.
- [ ] Tested with `/ql reload` + trigger/complete/reset on a fresh world.
