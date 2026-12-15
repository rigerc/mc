---
name: pack-test
description: Test a pack - verify fresh client and server installs, and when the user says so, launch it and run a smoke test through the game bridge (world load, frame and tick stats, log scan).
argument-hint: "[pack id] [launch] [--via riven]"
---

Test the pack named after the command (default: the only pack). `launch` in the arguments allows a game launch; `--via riven` uses the Riven-installed instance.

Use the `mcdev` skill. Long commands take minutes: run them in the background and follow their output. Detect the backend by marker (`pack.toml` = packwiz, `riven.json` = Riven).

1. **Install checks** (no launch): `tools/local/mcdev.sh check` and `tools/local/mcdev.sh riven-check`. Stop and report on failure.
2. **Launch only if the arguments say `launch` or the user confirms now**: it opens a real game with their account. Never while they are playing.
   - packwiz pack: `tools/local/mcdev.sh up` (Prism `<id>-dev`, mc-mcp bridge). `--via riven` uses `tools/local/mcdev.sh --via riven up` (separate `<id>-riven`).
   - Riven pack: **ask the runtime** — Prism dev instance (`mcdev up`, has mc-mcp bridge/spark/dev options) or native Riven test (`mcdev test`, Riven launcher `_dev-<id>`, Riven account/settings, no bridge). There is no default; wait for the answer. If they pick native test, `mcdev test` is the command (and step 3's bridge checks do not apply).
3. **Smoke test** with the `playtester` agent once the game is up (Prism/bridge path only; it uses the `minecraft` MCP server; reconnect it after launch):
   - title screen reached; `status`, `mods` (the pack's mods all loaded), `mixins` (no failures);
   - create or join a singleplayer world, wait for `world_loaded`;
   - `frame_stats` and `tick_stats` for about 60 s standing still, then after a short walk or teleport into new chunks;
   - `tools/local/mcdev.sh logs` after the game exits.
4. **Report**: pass/fail per step, FPS and MSPT figures, errors and warnings from the log grouped by mod, and suggested next steps (`/pack-perf` for performance). File beads issues for real problems if the user agrees.

Never enable `run_command` or use `ghost_*` tools; state any `config_set` or teleport made in the test world.
