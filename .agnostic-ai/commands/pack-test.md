---
name: pack-test
description: Test a pack - verify fresh client and server installs, and when the user says so, launch it and run a smoke test through the game bridge (world load, frame and tick stats, log scan).
argument-hint: "[pack id] [launch] [--via riven]"
---

Test the pack named after the command (default: the only pack). `launch` in the arguments allows a game launch; `--via riven` uses the Riven-installed instance.

Use the `mcdev` skill. Long commands take minutes: run them in the background and follow their output.

1. **Install checks** (no launch): `tools/local/mcdev.sh check` and `tools/local/mcdev.sh riven-check`. Stop and report on failure.
2. **Launch only if the arguments say `launch` or the user confirms now**: it opens their real game with their account. Never while they are playing. With `--via riven`, use `tools/local/mcdev.sh --via riven up` (separate `<pack>-riven` instance).
3. **Smoke test** with the `playtester` agent once the game is up (it uses the `minecraft` MCP server; reconnect it after launch):
   - title screen reached; `status`, `mods` (the pack's mods all loaded), `mixins` (no failures);
   - create or join a singleplayer world, wait for `world_loaded`;
   - `frame_stats` and `tick_stats` for about 60 s standing still, then after a short walk or teleport into new chunks;
   - `tools/local/mcdev.sh logs` after the game exits.
4. **Report**: pass/fail per step, FPS and MSPT figures, errors and warnings from the log grouped by mod, and suggested next steps (`/pack-perf` for performance). File beads issues for real problems if the user agrees.

Never enable `run_command` or use `ghost_*` tools; state any `config_set` or teleport made in the test world.
