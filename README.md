# Minecraft modpacks (NeoForge 1.21.1)

Modpack development and testing with [packwiz](https://packwiz.infra.link/), [Prism Launcher](https://prismlauncher.org/) and [Riven](https://github.com/BX-Team/Riven), plus agent skills for quest books and profiling. Started from the `1.21.1-NeoForge` branch of [Furglitch/mc-modpack-template](https://github.com/Furglitch/mc-modpack-template).

## Layout

| Path | What |
|---|---|
| `packs/<id>/` | One packwiz pack per folder (`pack.toml`, `index.toml`, `mods/*.pw.toml`, configs, KubeJS). Today: `pack-b`. |
| `server/` | Dedicated-server start scripts and JVM args, bundled into the server zip by CI. |
| `quests/` | Quest plans: `questlog/<pack>/` (Questlog) and `boundless/<pack>/` (Boundless: Quests), committed; `.work/<pack>/` is gitignored scratch. |
| `tools/local/` | `mcdev.sh` wrapper and its local state: download cache, `manual/` jars, personal `local.env`, dev option overrides. |
| `.agnostic-ai/` | Source of truth for agent config: skills, rules, hooks, MCP servers. `agnostic-ai sync` generates `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.agents/`, `.opencode/`, `.pi/`, `.codex/`. |

## Local testing

```bash
tools/local/mcdev.sh status          # pack, instance, ports
tools/local/mcdev.sh up              # refresh, serve locally, sync the <pack>-dev Prism instance, launch
tools/local/mcdev.sh check           # fresh client + server installs verified against index.toml
tools/local/mcdev.sh update-test     # add/remove/config/version bump applied on a scratch copy
tools/local/mcdev.sh report          # HTML report: mods, quest books, KubeJS
tools/local/mcdev.sh --pack <id> …   # with several packs
```

Copy `.agnostic-ai/skills/mcdev/assets/local.env.example` to `tools/local/local.env` for your Prism account, Prism path and memory. Every dev instance also gets the mc-mcp bridge mod and spark (never shipped in the pack), so agents can drive and profile the running game through the `minecraft` MCP server at `127.0.0.1:47860`.

## Pack-report site

Reports are built on your machine, never in CI, and served by GitHub Pages from the `gh-pages` branch (Settings → Pages → Deploy from a branch → `gh-pages`, `/`):

```bash
tools/reports/publish.sh             # every pack; or: publish.sh <id> ...
tools/reports/publish.sh --push      # same, then push gh-pages
```

It installs each pack's client mods into `tools/local/.cache/pack-report/<id>/` for item icons, writes `<id>/index.html` and the site index into a `gh-pages` worktree at `tools/local/.cache/gh-pages/`, and commits there. Mods whose authors block third-party downloads are skipped.

## Agent skills

| Skill | For |
|---|---|
| `packwiz` | Adding, updating and removing mods; pack metadata; exports |
| `mcdev` | Launching and testing in Prism, logs, reports, JEI recipe export |
| `riven` | The `riven` CLI: importing, checking and installing packs |
| `qg-questlog` | Questlog quest books |
| `qg-boundless` | Boundless: Quests quest books |
| `spark` | Profiling lag, TPS, FPS and memory |

Commands for the usual work: `/pack-new`, `/pack-add`, `/pack-audit`, `/pack-test`, `/pack-perf`, `/pack-release`, with the `mod-scout`, `pack-auditor` and `playtester` subagents (Claude Code, Codex, OpenCode; Pi gets the commands as prompts).

Each skill works on its own when copied into another project. The two quest skills share their graph code as identical copies; `tools/skills/sync_shared.py` keeps them in step.

## CI

GitHub Actions build the pack exports (CurseForge; Modrinth is switched off in `modpack-build.yml`) and the server zip, refresh the packwiz index, and run the weekly mod and loader updates.

Task tracking uses [beads](https://github.com/gastownhall/beads) (`bd ready`).
