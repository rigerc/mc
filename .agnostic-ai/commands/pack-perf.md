---
name: pack-perf
description: Diagnose pack performance (low FPS, high MSPT, lag spikes, memory/GC) with spark, and point at the mods or settings responsible.
argument-hint: "[symptom, e.g. 'fps drops near bases' or 'server tps low'] [pack id]"
---

Investigate the performance problem described after the command name (default pack: the only one).

Use the `spark` skill (and `mcdev` for launching).

1. Pin down the symptom: client FPS or server TPS/MSPT, constant or spikes, where and when (world load, exploring new chunks, a base, idle), and the hardware. Ask only what the arguments do not say.
2. Get data, preferring what needs no launch: an existing spark profile in the dev instance's `config/spark/`, or a spark link the user gives. Otherwise, **with the user's go-ahead** (it opens their game), `tools/local/mcdev.sh up`, reproduce the situation, and profile through the `minecraft` MCP server (`spark_start`/`spark_stop` with `side: "server"` in singleplayer, long timeout on stop; `frame_stats`, `tick_stats`, `jvm_state`). Never upload a profile unless the user asks.
3. Read the profile as the spark skill describes: top threads and methods, attribute time to mods, GC pauses and heap, worldgen versus ticking versus rendering.
4. Report the top causes with evidence (percentages, methods, mod ids) and concrete changes ranked by expected gain and risk: a config value, a mod swap, JVM flags (`server/user_jvm_args.txt` for servers), Distant Horizons or shader settings. Make changes only after the user picks them, then measure again the same way.
