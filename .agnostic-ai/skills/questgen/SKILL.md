---
name: questgen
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
- **In this repo `<config>` is `<pack>/config`**, where `<pack>` is `packs/<id>`: save quests to
  `<pack>/config/questlog/quests/<chapter>/<id>.json` and chapters to
  `<pack>/config/questlog/chapters/<id>.json`. Ask which pack if it is unclear.
- **In this repo plans, progress and scratch output have fixed homes** (all at
  the repo root, never inside a pack folder; `<id>` below is the pack id (the
  `packs/` folder name):

  | What | Path | Git |
  |------|------|-----|
  | Approved plan + progress, real Questlog JSON | `quests/plans/<id>/` (`chapters/*.json`, `quests/<chapter>/*.json`) | committed |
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
  `render_book.py quests/plans/<id>/ -o quests/.work/<id>/plan_preview.html` —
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
  hand-off. Read when the target is a packwiz pack (always, in this repo).

Scripts (run each with `--help` for flags):

- [scripts/pack_graph.py](scripts/pack_graph.py) — offline pack scanner: item
  inventory, display names, recipe graph, tiers, per-mod palettes, loot,
  the Questlog mod's real schema (`questlog_schema`, read from its jar), plus
  a `<graph>.mods.md` mod-context sidecar. Stages packwiz packs first.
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

0. **Interview the user (optional).** Start step 0 by explicitly asking the
   user — via your ask-user tool — whether they want to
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
   (step 3), style → sort_order ranges and field conventions (step 4), depth →
   how much step 6 writes, rewards → the lean/standard/generous multiplier,
   target → where files are written.

1. **Inventory the pack and build the recipe graph first** — everything after
   this reads from it. Run `scripts/pack_graph.py` (offline, no game launch;
   in this repo with the explicit `-o`/`--stage` paths from "Where things
   live"). It produces the item inventory, tag-resolved recipe graph,
   earliest-obtainable tiers, per-mod palettes, loot obtainability and the
   Questlog schema in one JSON, plus a `<graph>.mods.md` sidecar. Read the
   sidecar to learn what each mod adds before planning chapters or writing
   copy; `--context-scope questline` narrows it to mods with real recipe
   chains. If the scanner warns about KubeJS scripts without `--dump`, or
   about mods it could not download, the graph is partial — see the
   authoring guide's "Building the recipe graph" and references/packwiz.md.
   Every reward must come from this inventory; fall back to vanilla only if a
   mod's content can't be found, and say so. Wrong IDs fail silently at claim
   time.
2. **Plan before writing.** List the mods/features on the critical path, split
   the game into stages (early: hand tools, starter food; mid: machines/magic,
   nether, automation; late: high-tier crafts, bosses), and note every place a
   player would need outside knowledge — each one gets a quest that explains it.
3. **Create chapters** — one per mod or progression stage is the usual split.
   Every chapter file needs a `name` and `icon`.
4. **Build the skeleton in the plan dir**: for each chapter, a real chapter
   JSON (`quests/plans/<id>/chapters/<chapter>.json`) and the entry quest plus
   its milestone chain as real quest JSON
   (`quests/plans/<id>/quests/<chapter>/<quest>.json`). Link milestones with
   `questlog:quest_complete` in `prerequisites` (prerequisites is a list of
   *objective* objects, not quest ID strings). Leave `objectives`/`rewards`
   simple stubs at this stage.
5. **Get sign-off before bulk writes.** When replacing an existing chapter or
   writing more than a handful of quests into a live book, show the plan
   first and get approval before touching files: one line per quest (title,
   objective, headline reward, sort_order, prerequisite chain), presented
   via your ask-user tool with an approve/adjust choice. Render the plan as
   a pretty HTML preview with `scripts/render_book.py quests/plans/<id>/` (a
   plan dir renders exactly like a book; without `-o` it writes
   `quests/.work/<id>/plan_preview.html`) and show that file/path to the user
   alongside the text summary so they can review the full book at a glance.
   Adjust and re-show if the user redirects structurally. Small additions to an
   existing chapter can skip this.
6. **Fill in objectives and rewards** per the references. Prefer existing,
   testable objectives; never leave a quest with zero objectives (it completes
   instantly) unless it's an intentional lore/read-only entry. Plan rewards
   from the graph's per-mod palettes (use `scripts/palette.py` to print one
   compactly), and verify every item ID with `validate.py --check-ids`
   before moving on. **Keep the approved plan on disk as real Questlog JSON**
   (`quests/plans/<id>/chapters/<chapter>.json` +
   `quests/plans/<id>/quests/<chapter>/<quest>.json`) and generate the live
   files from it — it is the source of truth for the bulk write and for
   phase-2 resumption, and it makes any deviation from the signed-off plan
   diffable. Update each quest's and chapter's `status` in place as it
   advances, and promote approved work by copying those files into
   `<pack>/config/questlog/` unchanged (see "Where things live").
7. **Validate**: run the bundled `scripts/validate.py` on the pack — or on
   the plan dir, which has the same `chapters/` + `quests/` layout and gets the
   same checks — passing the quest graph from step 1. It checks structure,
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
   fresh world for pacing. In this repo the game is launched only with
   `tools/local/mcdev.sh up --pack <id>` (see the `mcdev` skill), and only when
   the user asks — it opens their real game. The `/ql` commands need
   `run_command`, which the dev instance leaves off by default, so hand the
   user the exact commands to type rather than running them yourself.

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
  every quest; `validate.py` aims for ~40% and warns outside 16–66%); the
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
