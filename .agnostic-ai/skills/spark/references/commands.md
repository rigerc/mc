# spark command reference

Source: https://spark.lucko.me/docs/Command-Usage

Use `/spark` on servers (including the integrated server), `/sparkc` on the client. `/sparkb` and `/sparkv` are for BungeeCord and Velocity proxies. Each subcommand needs the permission `spark` or `spark.<subcommand>` (on a server, op is enough).

## profiler

Controls the sampler.

| Command | Effect |
|---|---|
| `profiler start` | Start in default mode (CPU, default interval 4 ms) |
| `profiler info` | Current status |
| `profiler open` | Open the viewer without stopping |
| `profiler stop` | Stop and upload, print link |
| `profiler cancel` | Stop without uploading |

Start flags:

- `--timeout <seconds>`: auto-stop.
- `--interval <ms>`: sample interval (default 4).
- `--thread *` all threads; `--thread <name>` one thread; `--thread <pattern> --regex` threads matching a regex.
- `--only-ticks-over <ms>`: record only samples from ticks slower than this.
- `--combine-all`: merge all threads under one root.
- `--not-combined`: do not group thread-pool threads.
- `--ignore-sleeping`: skip samples from sleeping threads.
- `--force-java-sampler`: use the Java sampler instead of async-profiler.
- `--alloc`: profile memory allocations instead of CPU.
  - `--alloc-live-only`: keep only objects not yet garbage collected at the end.
  - `--interval <bytes>` with `--alloc`: sample every N bytes (default 524287, 512 KB).

Stop flags:

- `--comment <text>`: attach a comment in the viewer.
- `--save-to-file`: save under the spark config directory instead of uploading.

## health, ping, tps

- `health`: live dashboard (updates every 10 s) in the viewer; `health upload` static report; `health show` prints to chat; `--memory` adds JVM memory detail; `--network` adds network usage.
- `ping`: average player round trip; `--player <name>` for one player.
- `tps`: TPS and MSPT plus CPU usage.

## tickmonitor

Toggles tick monitoring (chat alert for slow ticks).

- `--threshold <percent>`: report ticks that exceed the average tick duration by this percent (default 100).
- `--threshold-tick <ms>`: report ticks longer than this absolute duration.
- `--without-gc`: do not report GC activity.

## Memory

- `gc`: GC history.
- `gcmonitor`: toggle GC event monitoring.
- `heapsummary`: heap histogram, uploaded to the viewer. `--run-gc-before` is deprecated.
- `heapdump`: write an `.hprof` file to disk. `--compress gzip|xz|lzma`. `--include-non-live` and `--run-gc-before` are deprecated.

## activity

`activity [--page <n>]`: recent spark actions (profiles, dumps) with links.

## Standalone

spark can also attach to any JVM outside Minecraft (docs: `standalone`); not relevant to this pack.
