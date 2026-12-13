---
name: mcdev
description: Launch, test and debug this packwiz modpack locally. Use when asked to run, launch, playtest or smoke-test the pack, check that it installs, test an add/remove/update of mods, read game logs or crash reports, or use the minecraft MCP tools. Wraps tools/local/mcdev.sh (dedicated Prism instance + local packwiz server) and the minecraft MCP server (mc-mcp bridge mod + spark).
---

# mcdev: local launch and testing

## Launch and test

Always go through `tools/local/mcdev.sh` from the repo root. It works on one pack at a time, a folder in `packs/<id>/`: with exactly one pack it is used automatically, otherwise pass `--pack <id>` (or set `MCDEV_PACK`). Each pack gets its own Prism instance `<id>-dev`, and only one game can run at once because the MCP bridge port is fixed (`up` refuses a second one). `mcdev packs` lists packs; `mcdev new-pack <id> [--name N] [--mc V] [--neoforge V] [--from <id>]` creates `packs/<id>/`, copying the Minecraft and NeoForge versions from `--from` or the selected pack by default. Downloaded jars are shared; logs and check scratch dirs are per pack. CI builds every pack (`.github/scripts/list-packs.sh` lists them for the workflow matrices).

| Goal | Command |
|---|---|
| Launch the pack in a real game | `tools/local/mcdev.sh up` |
| Install only, no launch | `tools/local/mcdev.sh sync` |
| Prove a fresh client and server install matches the index | `tools/local/mcdev.sh check` |
| Prove an add/remove/config/version bump applies cleanly (scratch copy) | `tools/local/mcdev.sh update-test` |
| Read the last game log and any crash | `tools/local/mcdev.sh logs` |
| Instance, versions, ports | `tools/local/mcdev.sh status` |
| Wipe the dev instance (deletes saves) | `tools/local/mcdev.sh reset` |

Edit the pack, run `packwiz refresh` in the pack folder, then re-run `up`; there is no push or export step. Long commands (`up`, `check`, `update-test`) take minutes: run them in the background and poll the log instead of blocking.

## Rules

- `up` starts the user's real game with their Microsoft account. Run it only when asked, not during their play session. Never touch tokens or logins.
- `reset` deletes saves. Ask first.
- Mods CurseForge will not serve through its API are copied from `tools/local/manual/` automatically. If `mcdev` prints "manual downloads needed", give the user the exact URL and filename it prints; do not look for another source.
- `check` verifies freshly installed, never-launched directories. Config hashes in the played dev instance legitimately differ because mods rewrite their configs; do not report those as failures.
- The repo pack in git can differ from the local one: the local refresh includes files git ignores (resource-pack and datapack zips, a few generated configs). If `git status` shows `packs/<id>/index.toml` modified after an `mcdev` run, that is why; say so instead of committing it blindly.

## Dev game options

`mcdev up` and `mcdev sync` set a few `options.txt` keys in the dev instance (GUI scale 2, 70 FPS cap, windowed, no pause on focus loss, no accessibility onboarding or multiplayer warning) from `tools/local/defaults/`. Layers, later wins: `options.txt` (all packs), `<pack-id>/options.txt`, `local.txt` (gitignored, personal). Files use Minecraft's own `key:value` lines and only the named keys are touched; everything else (keybinds, resource packs) is kept. They are enforced every run, so an in-game change lasts until the next `up`: put lasting changes in `local.txt`, or set `MCDEV_KEEP_OPTIONS=1` to skip for a run. A brand-new instance with no `options.txt` starts from the pack's `config/defaultoptions/options.txt` (what players get) plus these overrides. These never go into a pack; to change what players get, edit the pack's Default Options config instead. While the game runs, the bridge's `video_set` changes video options live.

## Bridge mod and the `minecraft` MCP server

Every launched modpack runs with the `mc-mcp` mod (watdafawx/mc-mcp) and the spark profiler. `mcdev up` and `mcdev sync` install them into the pack's `<id>-dev` instance only, never into the pack folder (players must not receive them). The jar is downloaded from the project's latest GitHub release and checked against the SHA-256 GitHub records for the asset (the project publishes no checksum file, so this proves integrity, not trust). spark is reused if the pack ships it, otherwise fetched from Modrinth and SHA-512 checked. An `mcmcp*.jar` in `tools/local/manual/` overrides the download; `MCDEV_REQUIRE_BRIDGE=1` makes a missing build an error; `MCDEV_MCP_TAG` pins a release. mc-mcp is NeoForge-only.

The MCP server is `minecraft` (`.agnostic-ai/mcps/minecraft.yaml`), a plain HTTP server at `http://127.0.0.1:47860/mcp`. The endpoint is loopback-only, rejects non-local browser origins, and needs no token. Nothing secret lives in git or in any agent config.

- The endpoint exists **while the game is running** (the title screen is enough for client tools; world tools need a world). Sequence: `mcdev up`, then (re)connect the `minecraft` server in the host (`/mcp` in Claude Code). Before that the tools fail with a connection error; that is not a bug.
- Start with the read tools: `status`, `frame_stats`, `tick_stats`, `client_world_state`, `server_world_state`, `jvm_state`, `mods`, `mixins`, `config_list`, `measure`. Profile with `spark_start`, `spark_stop`, `spark_analyze`, `spark_status`.
- Action tools (`[action]` in the tool list: `click`, `key`, `look`, `teleport`, `spot_save`, `config_set`, `video_set` and so on) are **always enabled** in the dev instance: `mcdev up`/`sync` set `[features] actions = true` in `config/mcmcp-common.toml` every time. It is a throwaway test game, but `config_set` and teleports still change it, so say what you changed. `run_command` needs `actionsCommands`, which stays off; do not enable it unless the user asks.
- **Getting into a world** (uses the action tools): `screen` lists the current screen's widgets with GUI coordinates, `click` presses one. From the title screen, click Singleplayer; with no saves it goes straight to Create New World, then click Create New World and poll `status` until `world_loaded` is true (a call can answer "game thread did not answer within 10 s" while loading; retry). Joining an existing world works the same way through its list entry.
- **spark:** call `spark_start` and `spark_stop` with `side: "server"` in singleplayer. The default `client` side is refused because spark's background profiler (started with the integrated server) already owns the JVM's async profiler, and the follow-up `spark_stop` then hangs. Starting on `server` stops the background profiler first. Give `spark_stop` a long timeout (it analyses the profile). Profiles are saved in `config/spark/` and `spark_analyze` re-reads them without uploading anything.
- Do not use the `ghost_*` tools, the architect builder or the chat channel bridge: they are LLM build and chat features, not part of local testing.
- If a port conflict or disabled endpoint is suspected, check `[client]` in `config/mcmcp-common.toml` (enabled, bind, port, token). Never print a token if one is set.
