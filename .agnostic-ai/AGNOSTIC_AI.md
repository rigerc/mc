# Project Instructions for AI Agents

This file provides instructions and context for AI coding agents working on this project.

## Project Overview

This repo is for developing **NeoForge 1.21.1 Minecraft modpacks**. Each pack uses one backend: [packwiz](https://packwiz.infra.link/) (`pack.toml`) or [Riven](https://github.com/BX-Team/Riven) (`riven.json`) — never both manifests in one pack. It is based on the `1.21.1-NeoForge` branch of [Furglitch/mc-modpack-template](https://github.com/Furglitch/mc-modpack-template).

- `packs/<id>/` — every modpack, one backend per folder. packwiz: `pack.toml`, `index.toml`, `.pw.toml` metadata + pack-root configs. Riven: `riven.json` + `overrides/{common,client,server}/` + `local/`. Run the pack's native tool from inside the pack folder. Create one with `tools/local/mcdev.sh new-pack <id> --format packwiz|riven` (ask which backend when it is not specified; no silent default), list with `mcdev packs`. Work on one pack at a time ("the pack" below); with several packs, pass `--pack <id>` to `mcdev`. CI discovers packs via `.github/scripts/list-packs.sh` (packwiz workflows filter to packwiz packs).
- `server/` — dedicated server startup scripts and Java args, bundled into the server zip by CI. Never add `libraries/`, `world/`, `logs/`, `eula.txt` or ops/whitelist/ban files.
- `quests/` — quest plans (`questlog/<pack>/`, `boundless/<pack>/`, committed), backups, and the gitignored scratch `.work/<pack>/`.
- `tools/local/` — this repo's mcdev wrapper and state (`.cache/`, `manual/` jars, personal `local.env`, `defaults/` option overrides); `tools/tests/` — repo-level tests on real pack data; `tools/skills/sync_shared.py` — keeps the two quest skills' shared files identical; `tools/reports/` — builds the pack-report site (below).
- `.github/` — workflows that build/refresh/update packs (currently packwiz-filtered; Riven-aware branching is incremental).

### Pack rules (by backend)

- Target versions: Minecraft `1.21.1`, NeoForge (version pinned in the pack manifest).
- **packwiz packs**: prefer packwiz commands (`packwiz modrinth add`, `packwiz curseforge add`, `packwiz update`, `packwiz remove`) over hand-editing `.pw.toml` or `index.toml`. Never invent mod IDs, file IDs, URLs or hashes. After manual changes run `packwiz refresh`. Use the `packwiz` skill.
- **Riven packs**: author with native Riven commands (`riven init/add/remove/update/pin/bump`, `riven check`). Never hand-edit `riven.json`. `riven import packwiz` is scratch audit only, not the authoring path. Use the `riven` skill.
- Only add mods that support NeoForge 1.21.1. Set correct `side` (client/server/both) and mark optional mods deliberately.

### Questlog quests

- Save all Questlog files under `<pack>/config/questlog/` (`<pack>` = `packs/<id>`; the pack root is a game directory, so this is the game's `config/questlog/`):
  - chapters → `<pack>/config/questlog/chapters/<id>.json`
  - quests → `<pack>/config/questlog/quests/<chapter>/<id>.json` (one subfolder per chapter, e.g. `main/`, `create_basics/`)
- File paths are the IDs (`questlog:<relative path without .json>`). Do not rename or move existing quest/chapter files.
- Questlog plans, progress and scratch output never go inside a pack folder. Use this layout at the repo root, with `<pack>` the pack id (the `packs/` folder name, e.g. `pack-b`):
  - `quests/questlog/<pack>/` — **committed**. The approved plan, stored as real Questlog JSON: `chapters/<chapter>.json` plus `quests/<chapter>/<quest>.json` (same schema as the live book; file paths are the IDs, exactly as under `config/questlog/`). Add an extra `"status"` key on each chapter and quest (`planned` → `written` → `validated` → `tested`) for plan progress; the game ignores it, `render_book.py` shows it, `validate.py` only warns on unknown values. This is the source of truth for bulk writes and for resuming work in a later session; promote approved work by copying the files into `<pack>/config/questlog/` unchanged (no schema translation). Update `status` as you go.
  - `quests/.work/<pack>/` — **gitignored**, regenerable. Quest graph and mod-context sidecar (`quest_graph.json`, `.mods.md`), HTML previews, validator reports, and the staged instance (`stage/`). Pass these paths explicitly (`pack_graph.py <pack dir> -o quests/.work/<pack>/quest_graph.json --stage quests/.work/<pack>/stage`); never rely on the script defaults.
  - Do not use `/tmp` or the home cache for quest-skill output.
- After writing quests, for a **packwiz** pack tell the user to run `packwiz refresh` from the pack folder (do not hand-edit `index.toml`). For a **Riven** pack no refresh is needed; do not hand-edit `riven.json`.
- Use the `qg-questlog` skill for Questlog quest work.

### Boundless quests

- For Boundless: Quests (`boundless-quests`) books use the `qg-boundless` skill. pack-b ships both Questlog and Boundless on purpose; keep both books.
- Live book: `<pack>/config/boundless/questpacks/<pack>/` (a questpack: `boundless/pack.json` + `data/<ns>/quests/{categories,sub-category,<category>}/...`). Quest IDs are the `"id"` fields and are global; do not rename existing ones. Number file names, because list order is the file path.
- Plans: `quests/boundless/<pack>/` — **committed**, itself a questpack root with an extra `"status"` key per file (`planned` → `written` → `validated` → `tested`). Promote with `cp -rf quests/boundless/<pack>/. <pack>/config/boundless/questpacks/<pack>/`.
- Scratch: `quests/.work/<pack>/boundless/` (graph, previews, reports); the staged instance `quests/.work/<pack>/stage/` is shared with qg-questlog. Never ship the runtime folders `config/boundless/{backups,quest_state,pins,exports}`.
- After writing quests, for a **packwiz** pack tell the user to run `packwiz refresh` from the pack folder. For a **Riven** pack no refresh is needed.

### Local testing and launching (mcdev)

- Launch the pack only with `tools/local/mcdev.sh up` (sync a dedicated Prism dev instance and launch; add `--pack <id>` for a pack under `packs/`). Never hand-build instances or import exported zips to test. Other commands: `sync`, `test` (Riven native), `check`, `update-test`, `logs`, `status`, `reset`, `report`, `clean-work`, `export-recipes`, `packs`, `new-pack`.
- `tools/local/mcdev.sh` is a wrapper: the script lives in the `mcdev` skill (`.agnostic-ai/skills/mcdev/scripts/mcdev.sh`), and the wrapper points its state at `tools/local/` (`MCDEV_HOME`). Personal settings (Prism account, paths, memory) go in `tools/local/local.env` (gitignored; template in the skill's `assets/local.env.example`), never in a committed file.
- `up` opens the user's real game with their account: run it only when asked. `reset` deletes saves: ask first.
- **Bridge mod.** Every launched modpack gets the `mc-mcp` mod (watdafawx/mc-mcp, NeoForge only) plus spark, installed by `mcdev` into the dev instance only, never into a pack folder. It serves the `minecraft` MCP server (registered in `.agnostic-ai/mcps/minecraft.yaml`, `127.0.0.1:47860`) while the game runs. `mcdev` always sets `actions = true` in the dev instance; `actionsCommands` (`run_command`) stays off unless the user asks. Do not use the `ghost_*` tools.
- Dev-only game options (GUI scale 2, 70 FPS cap, no pause on focus loss) come from the mcdev skill's `assets/defaults/options.txt`, overridable in `tools/local/defaults/` (`options.txt`, `<pack>/options.txt`, personal `local.txt`), and are applied to the dev instance on every `up`/`sync`; never put them in a pack.
- **Riven.** A Riven pack is authored natively (`riven init/add/remove/update/bump`; never hand-edit `riven.json`). `mcdev up/sync` for a Riven pack exports+installs into `<id>-riven` (bridge works). `mcdev test [--pull] [--new]` wraps native `riven test` (Riven launcher `_dev-<id>`, Riven account/settings, no bridge; requires a Riven build that has `test`). For a packwiz pack, `--via riven` imports into a scratch Riven project and installs into `<id>-riven` (packwiz stays source of truth); `mcdev riven-check` / `riven-install --dir <dir>` work for both. Never run `riven deploy`/`publish`/`gc`, and never mix installers in one folder.
- Use the `mcdev` skill for launch, test and MCP details.
- **Pack-report site.** HTML is generated locally only, never in CI. `tools/reports/publish.sh [<pack id> ...]` builds each pack's report (its own installer cache; mods whose authors block third-party downloads are skipped) into a `gh-pages` worktree at `tools/local/.cache/gh-pages`, rewrites the index and commits there. `--push` pushes `gh-pages`: only when the user asks. Pages serves that branch.

### Modpack workflows

- Commands: `/pack-new`, `/pack-add`, `/pack-docs`, `/pack-audit`, `/pack-test`, `/pack-perf`, `/pack-release` (`.agnostic-ai/commands/`). Subagents: `mod-scout` (mod research, read-only), `pack-auditor` (read-only audit), `playtester` (smoke test of a running dev game). None of them launches the game, commits or pushes without the user's say-so.

### Skills and syncing

- Skills must work standalone (copied into any project): no repo paths (`tools/local`, `packs/pack-b`, `.agnostic-ai/...`) inside a skill; project paths belong in this file. Scripts take paths as arguments.
- `qg-questlog` and `qg-boundless` each carry identical copies of the shared graph code (listed in `tools/skills/sync_shared.py`). Edit the qg-questlog copy, then run `python3 -B -I tools/skills/sync_shared.py` (or `--from qg-boundless` if you edited that one).
- Run skill tests with `python3 -B` (no `__pycache__` in skill folders).
- `.agnostic-ai/` is the source of truth for agent config (skills, rules, hooks). After changing anything there, run `agnostic-ai sync`. Do not edit generated files (`AGENTS.md`, `CLAUDE.md`, `.claude/`, `.agents/`, `.opencode/`, `.pi/`, `.codex/`) directly.

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:1105d646 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.

## Agent Context Profiles

The managed Beads block is task-tracking guidance, not permission to override repository, user, or orchestrator instructions.

- **Conservative (default)**: Use `bd` for task tracking. Do not run git commits, git pushes, or Dolt remote sync unless explicitly asked. At handoff, report changed files, validation, and suggested next commands.
- **Minimal**: Keep tool instruction files as pointers to `bd prime`; use the same conservative git policy unless active instructions say otherwise.
- **Team-maintainer**: Only when the repository explicitly opts in, agents may close beads, run quality gates, commit, and push as part of session close. A current "do not commit" or "do not push" instruction still wins.

## Session Completion

This protocol applies when ending a Beads implementation workflow. It is subordinate to explicit user, repository, and orchestrator instructions.

1. **File issues for remaining work** - Create beads for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **Handle git/sync by active profile**:
   ```bash
   # Conservative/minimal/default: report status and proposed commands; wait for approval.
   git status

   # Team-maintainer opt-in only, unless current instructions forbid it:
   git pull --rebase
   git push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this Beads block.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.
<!-- END BEADS INTEGRATION -->

Beads workflow guidance also lives in the `beads` skill (`.agents/skills/beads/SKILL.md`). `bd setup <recipe>` writes straight into generated files (`AGENTS.md`, `CLAUDE.md`); if you run it, move its changes into this file and run `agnostic-ai sync`, or the next sync drops them.

## Non-Interactive Shell Commands

**ALWAYS use non-interactive flags** with file operations to avoid hanging on confirmation prompts.

Shell commands like `cp`, `mv`, and `rm` may be aliased to include `-i` (interactive) mode on some systems, causing the agent to hang indefinitely waiting for y/n input.

**Use these forms instead:**
```bash
# Force overwrite without prompting
cp -f source dest           # NOT: cp source dest
mv -f source dest           # NOT: mv source dest
rm -f file                  # NOT: rm file

# For recursive operations
rm -rf directory            # NOT: rm -r directory
cp -rf source dest          # NOT: cp -r source dest
```

**Other commands that may prompt:**
- `scp` - use `-o BatchMode=yes` for non-interactive
- `ssh` - use `-o BatchMode=yes` to fail instead of prompting
- `apt-get` - use `-y` flag
- `brew` - use `HOMEBREW_NO_AUTO_UPDATE=1` env var
