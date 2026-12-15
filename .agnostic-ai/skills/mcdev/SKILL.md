---
name: mcdev
description: Launch, test and debug a Minecraft modpack (packwiz or Riven) locally in Prism Launcher. Use when asked to run, launch, playtest or smoke-test the pack, check that it installs, test an add/remove/update of mods, read game logs or crash reports, build an HTML pack report, export JEI recipes for quest work, or use the minecraft MCP tools. Bundles scripts/mcdev.sh and works with the minecraft MCP server (mc-mcp bridge mod + spark).
---

# mcdev: local launch and testing

## Launch and test

`mcdev` below means `bash <skill>/scripts/mcdev.sh` (`<skill>` = this skill's folder). If the project has its own wrapper script (its `CLAUDE.md`/`AGENTS.md` names it), use that: it sets the project's paths. Needs bash, python3 3.11+, curl, Java and Prism Launcher (Linux; `PRISM_BIN` points at the binary, default the AppImage in `~/Applications`).

**Project layout.** mcdev finds the project root from the current folder (or `MCDEV_ROOT`): either `<root>/packs/<id>/` (several packs; with exactly one it is used automatically, otherwise pass `--pack <id>` or set `MCDEV_PACK`) or `<root>/` as a single pack (its id is the folder name, lowercased). A pack is **one backend**: `pack.toml` (packwiz) or `riven.json` (Riven), never both. Each pack gets its own Prism instance (`<id>-dev` for packwiz, `<id>-riven` for Riven / `--via riven`), and only one game can run at once because the MCP bridge port is fixed (`up` refuses a second one). `mcdev packs` lists packs and their backend; `mcdev new-pack <id> --format packwiz|riven [--name N] [--mc V] [--neoforge V] [--from <id>]` creates `packs/<id>/` (multi-pack layout only, copies MC/loader from `--from` or the selected pack by default). With no `--format` mcdev asks; in a non-interactive run `--format` is required (no silent default).

**Project state** lives in `MCDEV_HOME` (default `<root>/.mcdev/`; add it to `.gitignore`): `.cache/` (downloads shared by every pack, per-pack logs and check dirs under `.cache/packs/<id>/`), `manual/` (hand-downloaded jars), `local.env` and `defaults/`. Quest-tool scratch (JEI exports, snapshots) goes to `MCDEV_WORK_DIR` (default `<root>/quests/.work`), per pack.

| Goal | Command |
|---|---|
| Launch the pack in a real game | `mcdev up` |
| Install only, no launch | `mcdev sync` |
| Play a Riven pack via Riven's native test instance (`_dev-<id>`, Riven account/settings; no bridge) | `mcdev test [--pull] [--new]` (Riven packs only) |
| Prove a fresh client and server install matches the pack | `mcdev check` (packwiz: index; Riven: `riven check` + hash/side verify) |
| Prove an add/remove/config/version bump applies cleanly (scratch copy) | `mcdev update-test` |
| Read the last game log and any crash | `mcdev logs` |
| Instance, versions, ports | `mcdev status` |
| Wipe the dev instance (deletes saves) | `mcdev reset` |
| HTML report of mods, quests and KubeJS | `mcdev report [file.html]` |
| Prune old quest-work snapshots (asks first) | `mcdev clean-work [--keep N] [--stage]` |
| Install a packwiz pack via Riven into the `<id>-riven` instance | `mcdev --via riven up` / `mcdev --via riven sync` |
| Riven dependency/conflict/loader check (both backends) | `mcdev riven-check` |
| Install the pack into any folder with Riven (server, Riven app instance) | `mcdev riven-install --dir <dir> [--side server]` |
| Export JEI recipes for the quest skills (launches the game) | `mcdev export-recipes` |
| Is that export still current? (no launch) | `mcdev export-recipes --check` |
| Export through Riven's own test instance instead of Prism (Riven packs) | `mcdev export-recipes --native` |

Personal settings (Prism account, Prism path, memory, offline name) go in `<MCDEV_HOME>/local.env` (`KEY=value` lines, only `MCDEV_*`, `PRISM_BIN`, `PRISM_DATA`; template `assets/local.env.example`). Environment variables win over it. With no `MCDEV_ACCOUNT`, Prism's default account is used. Never commit an account name.

Edit the pack, then re-run `up` (no push or export step). For a **packwiz** pack run `packwiz refresh` in the pack folder after manual changes; for a **Riven** pack use Riven commands (`riven add/remove/update/bump`) and do not hand-edit `riven.json`. Long commands (`up`, `check`, `update-test`) take minutes: run them in the background and poll the log instead of blocking.

## Rules

- `up` starts the user's real game with their Microsoft account. Run it only when asked, not during their play session. Never touch tokens or logins.
- `reset` deletes saves. Ask first.
- Mods CurseForge will not serve through its API are copied from `<MCDEV_HOME>/manual/` automatically. If `mcdev` prints "manual downloads needed", give the user the exact URL and filename it prints; do not look for another source.
- `check` verifies freshly installed, never-launched directories. Config hashes in the played dev instance legitimately differ because mods rewrite their configs; do not report those as failures.
- The pack in git can differ from the local one: a packwiz refresh includes files git ignores (resource-pack and datapack zips, a few generated configs). If `git status` shows a packwiz pack's `index.toml` modified after an `mcdev` run, that is why; say so instead of committing it blindly.

## JEI recipe export (`export-recipes`)

`up` and `sync` also install the dev-only `questgen_export` mod (source in `assets/jei-export/`, a Gradle project built from a copy so this folder stays clean; never copied into a pack) into the Prism dev instance (`<id>-dev` for packwiz, `<id>-riven` for Riven), next to mc-mcp and spark. NeoForge 1.21.1 packs only. The jar is built with the Gradle wrapper on first use and cached in `<MCDEV_HOME>/.cache/jei-export/<source hash>/` (Gradle downloads JDK 21 itself, so the first build takes minutes); a build failure only warns. If the pack has no JEI, `fetch_jei.py` installs one into the instance from Modrinth (pinned in `<MCDEV_HOME>/.cache/jei/`).

`mcdev export-recipes` (opens the user's real game: only when asked) writes `<instance>/minecraft/questgen-export.request` (`export=true`, `quit=true`; the mod deletes it when the export starts) and launches. It is a file, not JVM args, because a running Prism ignores edits to `instance.cfg`. If the instance has a world named `questgen` (or the one named by `MCDEV_EXPORT_WORLD`), Prism quick-play joins it; otherwise the user must create or join any singleplayer world (loot tables need the integrated server). The mod waits a few seconds in the world, spreads the work over client ticks, writes `<instance>/minecraft/questgen-export/` (`meta.json`, `categories.json`, `recipes/`, `registries/`, `loot/`, `errors.json`, then a `done` marker), and quits the game. mcdev copies the result to `<MCDEV_WORK_DIR>/<pack>/jei_export/`. `MCDEV_EXPORT_TIMEOUT` (seconds, default 3600) bounds the wait. In a running game, `/questgen export` does the same (the bridge's `run_client_command` can send it once `features.devClientCommands = true`).

`mcdev export-recipes --native` (Riven packs only; opens the user's real game: only when asked) exports through Riven's own test instance (`~/.local/share/riven/instances/_dev-<id>/minecraft`, override with `MCDEV_RIVEN_TEST_DIR`) instead of Prism. It adds the exporter (and JEI when the pack lacks it) to that instance, writes the request file and runs `riven test`; Riven keeps files it did not install, so they survive the rebuild. When the `done` marker appears the export is copied as above and the added jars are removed again, on failure too. There is no bridge, no dev options and no quick-play: the user joins a world when the game opens. The test instance must exist (run `mcdev test` once). `--native --check` checks the export against that instance.

`mcdev export-recipes --check` compares `jar_signature` in the export's `meta.json` with the instance's current top-level mod jars (names and sizes, ignoring mc-mcp, spark and the exporter) and reports fresh, stale or missing without launching (exit code 0 fresh, 1 stale, 3 missing). Non-NeoForge packs are refused; they use the offline jar scanner.

## Dev game options

`mcdev up` and `mcdev sync` set a few `options.txt` keys in the dev instance (GUI scale 2, 70 FPS cap, windowed, no pause on focus loss, no accessibility onboarding or multiplayer warning) Layers, later wins: `assets/defaults/options.txt` (this skill), then in `<MCDEV_HOME>/defaults/`: `options.txt` (all packs), `<pack-id>/options.txt`, `local.txt` (personal, keep out of git). Files use Minecraft's own `key:value` lines and only the named keys are touched; everything else (keybinds, resource packs) is kept. They are enforced every run, so an in-game change lasts until the next `up`: put lasting changes in `local.txt`, or set `MCDEV_KEEP_OPTIONS=1` to skip for a run. A brand-new instance with no `options.txt` starts from the pack's `config/defaultoptions/options.txt` (what players get) plus these overrides. These never go into a pack; to change what players get, edit the pack's Default Options config instead. While the game runs, the bridge's `video_set` changes video options live.

## Riven (`--via riven`, `riven-check`, `riven-install`, `test`)

Riven (the `riven` CLI, see the `riven` skill) is either the pack's backend or, for a packwiz pack, an alternate installer. A Riven-backed pack lives in `riven.json` + `overrides/` and is authored with native Riven commands (`riven add/remove/update/bump`), never by hand-editing `riven.json`.

- `mcdev up|sync` for a **Riven pack** exports a `.riven` and installs it into the Prism `<id>-riven` instance (so the bridge mod, spark, JEI and exporter still work). `mcdev --via riven up|sync` does the same for a **packwiz** pack by importing it into a scratch Riven project (`<MCDEV_HOME>/.cache/packs/<id>/riven/pack/`, never committed) — packwiz stays the source of truth there. Riven and packwiz-installer never share a folder.
- `mcdev riven-check` runs `riven check` in a Riven pack, or imports+checks a packwiz pack. Problems fail the command; unreadable jars are reported.
- `mcdev riven-install --dir <dir> [--side client|server] [-y]` installs into any folder (a dedicated server, a Riven app instance). It refuses the managed dev instances, the pack and the project folder, and a non-empty folder Riven did not install unless `-y`. Servers need the loader installed separately.
- `mcdev test [--pull] [--new]` is **Riven packs only** and wraps `riven test` (Riven's own launcher instance `_dev-<id>`, Riven account/settings; no mc-mcp bridge/dev options). `--pull` copies config drift back into `overrides/`. `riven test` is not in the 1.3.2 release but is in master/next pre-release builds, which may still print `riven 1.3.2`; mcdev detects it with `riven test --help` (never by version number) and errors clearly only if the installed binary lacks it.
- Never run `riven deploy`, `riven publish` or `riven gc` from here.

## HTML report (`report`)

`mcdev report [file.html]` runs `scripts/pack_report_builder.py` on the pack (default output `<MCDEV_HOME>/.cache/packs/<id>/pack-report.html`): mods by category, Questlog chapters, Boundless questpacks with dependency graphs, KubeJS files, with item icons and names read from the mod jars and the vanilla client jar. Run the script directly for other sources: `--mods-dir <dir>` (jars, default the pack's `mods/`, then the `<id>-dev` instance or a staged instance), `--vanilla-jar <jar>` (default from Prism's libraries or `~/.minecraft`), `--no-icons`, `--assets <path>` (repeatable). Boundless graphs need the `qg-boundless` skill next to this one or `QG_BOUNDLESS_SCRIPTS`; without it they are skipped.

## Bridge mod and the `minecraft` MCP server

Every launched modpack runs with the `mc-mcp` mod (watdafawx/mc-mcp) and the spark profiler. `mcdev up` and `mcdev sync` install them into the pack's `<id>-dev` instance only, never into the pack folder (players must not receive them). The jar is downloaded from the project's latest GitHub release and checked against the SHA-256 GitHub records for the asset (the project publishes no checksum file, so this proves integrity, not trust). spark is reused if the pack ships it, otherwise fetched from Modrinth and SHA-512 checked. An `mcmcp*.jar` in `<MCDEV_HOME>/manual/` overrides the download; `MCDEV_REQUIRE_BRIDGE=1` makes a missing build an error; `MCDEV_MCP_TAG` pins a release. mc-mcp is NeoForge-only.

The MCP server is `minecraft`, a plain HTTP server at `http://127.0.0.1:47860/mcp`. If the project has not registered it, add it to the agent's MCP config as an HTTP server with that URL (for Claude Code: `.mcp.json` → `{"mcpServers": {"minecraft": {"type": "http", "url": "http://127.0.0.1:47860/mcp"}}}`). The endpoint is loopback-only, rejects non-local browser origins, and needs no token. Nothing secret lives in git or in any agent config.

- The endpoint exists **while the game is running** (the title screen is enough for client tools; world tools need a world). Sequence: `mcdev up`, then (re)connect the `minecraft` server in the host (`/mcp` in Claude Code). Before that the tools fail with a connection error; that is not a bug.
- Start with the read tools: `status`, `frame_stats`, `tick_stats`, `client_world_state`, `server_world_state`, `jvm_state`, `mods`, `mixins`, `config_list`, `measure`. Profile with `spark_start`, `spark_stop`, `spark_analyze`, `spark_status`.
- Action tools (`[action]` in the tool list: `click`, `key`, `look`, `teleport`, `spot_save`, `config_set`, `video_set` and so on) are **always enabled** in the dev instance: `mcdev up`/`sync` set `[features] actions = true` in `config/mcmcp-common.toml` every time. It is a throwaway test game, but `config_set` and teleports still change it, so say what you changed. `run_command` needs `actionsCommands`, which stays off; do not enable it unless the user asks.
- **Getting into a world** (uses the action tools): `screen` lists the current screen's widgets with GUI coordinates, `click` presses one. From the title screen, click Singleplayer; with no saves it goes straight to Create New World, then click Create New World and poll `status` until `world_loaded` is true (a call can answer "game thread did not answer within 10 s" while loading; retry). Joining an existing world works the same way through its list entry.
- **spark:** call `spark_start` and `spark_stop` with `side: "server"` in singleplayer. The default `client` side is refused because spark's background profiler (started with the integrated server) already owns the JVM's async profiler, and the follow-up `spark_stop` then hangs. Starting on `server` stops the background profiler first. Give `spark_stop` a long timeout (it analyses the profile). Profiles are saved in `config/spark/` and `spark_analyze` re-reads them without uploading anything.
- Do not use the `ghost_*` tools, the architect builder or the chat channel bridge: they are LLM build and chat features, not part of local testing.
- If a port conflict or disabled endpoint is suspected, check `[client]` in `config/mcmcp-common.toml` (enabled, bind, port, token). Never print a token if one is set.
