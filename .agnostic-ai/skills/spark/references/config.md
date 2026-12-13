# spark configuration

Source: https://spark.lucko.me/docs/Configuration

All options are niche; defaults are fine for nearly everyone. Set them in one of:

- `config.json` in the spark mod folder (`config/spark/` for this pack; the file is not auto-generated)
- environment variable
- Java system property (`-Dspark.<option>=...` in JVM args)

| Option | Default | Env var | Notes |
|---|---|---|---|
| `backgroundProfiler` | `true` | `SPARK_BACKGROUND_PROFILER` | Profile continuously from startup; upload with the usual commands |
| `backgroundProfilerInterval` | `10` (ms) | `SPARK_BACKGROUND_PROFILER_INTERVAL` | Sample interval |
| `backgroundProfilerEngine` | `"async"` | `SPARK_BACKGROUND_PROFILER_ENGINE` | `"async"` or `"java"` |
| `viewerUrl` | `https://spark.lucko.me/` | `SPARK_VIEWER_URL` | Must end with `/` |
| `bytebinUrl` | `https://spark-usercontent.lucko.me/` | `SPARK_BYTEBIN_URL` | Upload target for profiles and heap summaries; must end with `/`. Point at a self-hosted bytebin to keep profiles off the public service |
| `bytesocksHost` | `spark-usersockets.lucko.me` | `SPARK_BYTESOCKS_HOST` | Live viewer socket host |
| `overrideTpsCommand` | `true` | `SPARK_OVERRIDE_TPS_COMMAND` | Bukkit only |
| `disableResponseBroadcast` | `false` | `SPARK_DISABLE_RESPONSE_BROADCAST` | Stop echoing command output to all admins |
| `maxStackDepth` | `300` | `SPARK_MAX_STACK_DEPTH` | Env/property only |
| `continuousProfilingHistorySize` | `60` | `SPARK_CONTINUOUS_PROFILING_HISTORY_SIZE` | Windows of ~1 min kept; env/property only. The public viewer rejects uploads over 10 MB (HTTP 413): lower this if hit |
| `useOsTmpDir` | `false` | `SPARK_USE_OS_TMP_DIR` | Use the OS temp dir instead of spark's own `tmp` folder |

Example `config.json`:

```json
{
    "backgroundProfiler": true,
    "backgroundProfilerInterval": 10
}
```

System property form: `java -Dspark.backgroundProfilerInterval=10 ...`. Env form: `export SPARK_BACKGROUND_PROFILER_INTERVAL=10`.
