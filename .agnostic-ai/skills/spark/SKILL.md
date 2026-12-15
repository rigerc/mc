---
name: spark
description: Profile and diagnose performance of a Minecraft (NeoForge, Forge or Fabric) modpack with the spark profiler. Use when asked about lag, low TPS or high MSPT, FPS drops, lag spikes, memory or GC problems, which mod is slow, heap dumps, reading a spark report or spark.lucko.me link, spark commands (/spark, /sparkc), spark config.json, or the spark_* tools of the minecraft MCP server.
---

# spark: profiling a modpack

spark is a sampling profiler plus health monitor. Docs: https://spark.lucko.me/docs. The pack (or the test instance) needs the `spark` mod; a packwiz pack ships it as `<pack>/mods/spark.pw.toml`. If the `mcdev` skill is installed, it puts spark into its dev instance and covers launching; this skill covers what to profile and how to read it.

## Pick the tool

| Symptom | Start with |
|---|---|
| Low TPS, "server overloaded", slow world | `/spark tps`, then a profiler run on the server |
| Low FPS, stutter on the client | client profile (`/sparkc`), thread `Render thread` |
| Spikes every few seconds or minutes | `tickmonitor`, then `profiler --only-ticks-over` |
| RAM growth, OutOfMemory, GC pauses | `/spark gc`, `gcmonitor`, `heapsummary` |
| "Which mod is the problem?" | profile, then the mods-by-self-time / Sources view |
| High allocation churn | `profiler start --alloc` |

## Commands

`/spark` on a dedicated or integrated server, `/sparkc` for the client side. Both need op (or the `spark` permission). Full flag list: `references/commands.md`.

```
/spark tps                                   # TPS, MSPT (min/median/95th/max), CPU
/spark health                                # live dashboard; `health show --memory` prints in chat
/spark profiler start --timeout 120          # CPU profile, auto-stop after 120 s
/spark profiler stop --save-to-file          # keep the profile local instead of uploading
/spark profiler start --only-ticks-over 60   # only record ticks slower than 60 ms
/spark profiler start --alloc                # memory allocation profile instead of CPU
/spark tickmonitor --threshold-tick 50       # chat alert on every tick over 50 ms
/spark gc / gcmonitor / heapsummary          # GC history, GC events, heap histogram
```

`profiler stop` uploads to spark.lucko.me and prints a link unless `--save-to-file` is given. Uploading sends the profile (class and method names, mod ids, thread names, system info, the player name) to a third party. Prefer `--save-to-file` and analyse locally; upload only when the user asks to share a link.

## Via the minecraft MCP server (local dev instance)

Needs a game running with the mc-mcp bridge mod (for example `mcdev up` from the `mcdev` skill). Profiles are saved to `config/spark/` and never uploaded.

1. `spark_status`: confirm spark is installed and see saved profiles.
2. Reproduce the load first (get into the world, go to the heavy area, let chunks and machines run). A profile of an idle title screen shows nothing.
3. `spark_start` with `side: "server"` in singleplayer. The default `client` side is refused because spark's background profiler already owns the async profiler. `extra` takes raw flags (`--only-ticks-over 60`, `--alloc`); `interval_ms` defaults to 4; `timeout_s` auto-stops and uploads, so prefer an explicit stop.
4. `spark_stop` with a long timeout (it analyses the profile). Returns threads, mods by self time and hot methods with callers. Add `tree: true` for the call tree, `thread` to pick another thread (default: Render thread + Server thread), `min_pct` and `max_depth` to trim.
5. `spark_analyze` re-reads the last or a named profile with other options without profiling again.

Idle time (parked, sleeping, waiting) is dropped by default, so percentages are the share of real work. Set `include_idle: true` to compare with the in-game viewer's numbers.

## Reading a profile

- **Threads.** `Server thread` runs the game loop; `Render thread` is the client frame loop. Worker pools (chunk gen, `Worker-Main-*`, mod pools) are grouped by default. Entries under `100%` are relative to that thread.
- **Follow the percentages.** Expand the highest-percentage child at each level. The tick loop shows as `MinecraftServer.runServer` → `tickServer`/`tickChildren` (work) and `waitUntilNextTick`/`Thread.sleep`/park (idle).
- **Sleep share is headroom.** Under 20% sleep: working hard. Under 5%: no spare capacity, lagging. These are averages: a healthy average can hide spikes, so use `--only-ticks-over`.
- **Self time vs total time.** Total includes callees; self is the method's own work. Blame by self time (flat view, bottom-up) for hot spots and by total time to find the subsystem.
- **Attribute to a mod.** Use the mods-by-self-time table (MCP) or the viewer's Sources view. Package names usually name the mod; for ambiguous ones check `mods` (MCP) or the `.pw.toml`. A mod that is slow only as the caller of vanilla code (e.g. `Level.getBlockEntity`, `Entity.tick`) still owns the cost: look at the frame above it.
- **Names.** On NeoForge 1.21.1 the game is Mojang-mapped at runtime, so the names are readable. In the web viewer pick the mappings dropdown only if names look scrambled.
- **TPS and MSPT.** 20 TPS = 50 ms per tick. MSPT median under 50 is healthy; check the 95th percentile and max for spikes.

## Workflow for "the pack lags"

1. Get TPS/MSPT and tick/frame stats first (`tick_stats`, `frame_stats` via MCP or `/spark tps`). Decide server-side or client-side before profiling.
2. Profile 1–2 minutes under the real load with `--timeout`. For spikes: `tickmonitor` first, then `--only-ticks-over` set above normal tick time and below the spike time (about 50–100 ms is typical, per the spark guide).
3. Report the top 3–5 mods or subsystems by self time with the evidence (percent, hot method), not a guess.
4. If a mod is the culprit, check its config, a newer version (`packwiz update <mod>`) and known issues before removing it. Pack changes go through the `packwiz` skill; re-profile after the change to confirm.
5. For memory: `heapsummary` shows what objects dominate. A `heapdump` writes a large `.hprof` file; ask before creating one and never commit it.

## Config and gotchas

- Optional `config/spark/config.json` (not generated), environment variables (`SPARK_*`) or `-Dspark.*` JVM properties. Options and defaults: `references/config.md`. The background profiler is on by default; `backgroundProfiler: false` turns it off.
- spark prints a "Java agent loaded dynamically" warning on Java 21+. It is harmless; spark falls back to a less effective class lookup. Add `-XX:+EnableDynamicAgentLoading` to JVM args to silence it (relevant to `server/` Java args if the user asks).
- The async-profiler engine (more accurate, no safepoint bias) is used automatically on Linux/macOS x86_64/aarch64 and falls back to the Java sampler elsewhere. In containers it may need `libstdc++`; without perf-events access it uses itimer mode, which is fine for Java code.
- Sampling is statistical: very short profiles or low load give noisy results. Do not conclude from a few seconds.
- Do not ship extra spark config or profiles inside a pack folder. Profiles and `.hprof` files belong outside the pack.
- Raw data of a shared profile: `https://spark.lucko.me/<id>?raw=1` (JSON metadata; add `&full=true` for everything, tens of MB). Only fetch links the user supplied.

## References

- `references/commands.md`: every `/spark` subcommand and flag.
- `references/config.md`: every config option with env var and system property names.
