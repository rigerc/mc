#!/usr/bin/env bash
# mcdev: launch a pack from this repo locally, in a dedicated Prism instance.
#
#   mcdev [-p|--pack <id>] <command>   (pack = a folder in packs/; optional when there is only one)
#
#   mcdev packs        list the packs in this repo (packs/<id>/)
#   mcdev new-pack <id> [--name N] [--mc V] [--neoforge V] [--from <id>]   create packs/<id>/
#   mcdev up           refresh index, serve the pack on localhost, sync, launch the game
#   mcdev sync         refresh index, serve the pack, run the installer only (no launch)
#   mcdev status       show pack, instance and server info
#   mcdev reset        delete the pack's dev instance game directory (asks first; -y skips)
#   mcdev check        fresh client+server installs, verified against index.toml (hashes, sides)
#   mcdev update-test  add/remove/config/version-bump on a scratch copy; confirm the diff applies
#   mcdev logs [dir]   summarise latest.log and any recent crash report
#   mcdev report [file.html]   build an HTML report for the selected pack
#   mcdev export-recipes [--check]   launch the game once with the JEI exporter, copy the result to
#                      quests/.work/<pack>/jei_export/ (NeoForge 1.21.1 only); --check: fresh/stale/missing, no launch
#
# Every pack lives in packs/<id>/ and gets the Prism instance <id>-dev. Only one game can run at a time (the MCP bridge port is fixed).
# Environment overrides: MCDEV_PACK, MCDEV_INSTANCE, MCDEV_ACCOUNT, MCDEV_OFFLINE, MCDEV_PORT,
# MCDEV_MEM_MAX, MCDEV_MEM_MIN, MCDEV_REQUIRE_BRIDGE, MCDEV_KEEP_OPTIONS, PRISM_BIN, PRISM_DATA.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TOOL_DIR="$ROOT/tools/local"
SHARED_CACHE="$TOOL_DIR/.cache"      # downloads shared by every pack (installer, mc-mcp, spark)
MANUAL_DIR="$TOOL_DIR/manual"        # hand-downloaded jars for any pack

# -p/--pack may appear anywhere before or after the command.
PACK="${MCDEV_PACK:-}"
_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    -p|--pack) [ $# -ge 2 ] || { echo "mcdev: $1 needs a pack id" >&2; exit 2; }; PACK="$2"; shift 2 ;;
    --pack=*)  PACK="${1#*=}"; shift ;;
    *)         _args+=("$1"); shift ;;
  esac
done
set -- "${_args[@]+"${_args[@]}"}"
[ -z "$PACK" ] || [[ "$PACK" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "mcdev: invalid pack id '$PACK' (use lowercase letters, digits, - and _)" >&2; exit 2; }

# No --pack: use the only pack in packs/, if there is exactly one. Otherwise PACK stays empty
# and every command that needs a pack stops in require_pack with the list of packs.
if [ -z "$PACK" ]; then
  _found=("$ROOT"/packs/*/pack.toml)
  if [ "${#_found[@]}" = 1 ] && [ -f "${_found[0]}" ]; then PACK="$(basename "$(dirname "${_found[0]}")")"; fi
fi
PACK_DIR="$ROOT/packs/${PACK:-_none_}"
CACHE_DIR="$SHARED_CACHE/packs/${PACK:-_none_}"   # per-pack logs, check and update-test scratch dirs

PRISM_BIN="${PRISM_BIN:-$HOME/Applications/PrismLauncher-Linux-x86_64.AppImage}"
PRISM_DATA="${PRISM_DATA:-$HOME/.local/share/PrismLauncher}"
INSTANCE_ID="${MCDEV_INSTANCE:-${PACK:-_none_}-dev}"
ACCOUNT="${MCDEV_ACCOUNT:-bsgb}"      # Prism profile name
OFFLINE="${MCDEV_OFFLINE:-}"          # set to a player name to launch offline instead
PORT="${MCDEV_PORT:-8123}"
MEM_MAX="${MCDEV_MEM_MAX:-8192}"
MEM_MIN="${MCDEV_MEM_MIN:-2048}"

INSTANCE_DIR="$PRISM_DATA/instances/$INSTANCE_ID"
MC_DIR="$INSTANCE_DIR/minecraft"
PACK_URL="http://127.0.0.1:$PORT/pack.toml"
INSTALLER_URL="https://github.com/packwiz/packwiz-installer-bootstrap/releases/latest/download/packwiz-installer-bootstrap.jar"
INSTALLER_JAR="$SHARED_CACHE/packwiz-installer-bootstrap.jar"

SERVER_PID=""
EXTRA_PRISM_ARGS=()   # extra Prism CLI args for launch_game (export-recipes adds quick-play)
JEI_EXPORT_SRC="$TOOL_DIR/jei-export"

log() { printf '\033[1;34m[mcdev]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[mcdev] %s\033[0m\n' "$*" >&2; }
die() { printf '\033[1;31m[mcdev] %s\033[0m\n' "$*" >&2; exit 1; }

need() { command -v "$1" >/dev/null 2>&1 || die "missing required command: $1"; }

pack_get() { # pack_get <section> [key]
  python3 -I -c '
import sys, tomllib
d = tomllib.load(open(sys.argv[1], "rb"))
v = d[sys.argv[2]]
if len(sys.argv) > 3:
    v = v[sys.argv[3]]
print(v)' "$PACK_DIR/pack.toml" "$@"
}

pack_loader() { # neoforge | fabric | quilt | (empty)
  local l
  for l in neoforge fabric quilt; do
    if python3 -I -c 'import sys,tomllib;sys.exit(0 if sys.argv[2] in tomllib.load(open(sys.argv[1],"rb"))["versions"] else 1)' \
         "$PACK_DIR/pack.toml" "$l"; then echo "$l"; return; fi
  done
}

find_packwiz() {
  if command -v packwiz >/dev/null 2>&1; then command -v packwiz
  elif [ -x "$HOME/.local/bin/packwiz" ]; then echo "$HOME/.local/bin/packwiz"
  else die "packwiz not found (install it or put it on PATH)"; fi
}

prism_java() {
  local j="$PRISM_DATA/java/java-runtime-delta/bin/java"
  if [ -x "$j" ]; then echo "$j"; else command -v java || die "no Java found"; fi
}

refresh_pack() {
  log "refreshing packwiz index"
  (cd "$PACK_DIR" && "$(find_packwiz)" refresh >/dev/null)
}

ensure_installer() {
  mkdir -p "$SHARED_CACHE"
  if [ ! -s "$INSTALLER_JAR" ]; then
    log "downloading packwiz-installer-bootstrap"
    curl -fsSL "$INSTALLER_URL" -o "$INSTALLER_JAR.tmp" && mv -f "$INSTALLER_JAR.tmp" "$INSTALLER_JAR"
  fi
}

# Set key=value in an INI file's [General] section (append if missing).
set_cfg() { # set_cfg <file> <key> <value>
  local file="$1" key="$2" value="$3"
  if grep -q "^${key}=" "$file"; then
    python3 -I - "$file" "$key" "$value" <<'PY'
import sys
path, key, value = sys.argv[1:4]
lines = open(path, encoding="utf-8").read().split("\n")
lines = [f"{key}={value}" if l.startswith(key + "=") else l for l in lines]
open(path, "w", encoding="utf-8").write("\n".join(lines))
PY
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}

ensure_instance() {
  local mc neo java
  mc="$(pack_get versions minecraft)"
  neo="$(pack_get versions neoforge)" || die "pack.toml has no neoforge version"
  java="$(prism_java)"
  # A running Prism only notices a new instance folder when it appears, so a new one is
  # built in Prism's own .tmp area and moved into place in a single step.
  local target="$INSTANCE_DIR" fresh=0
  if [ ! -d "$INSTANCE_DIR" ]; then
    fresh=1
    mkdir -p "$PRISM_DATA/instances/.tmp"
    target="$(mktemp -d "$PRISM_DATA/instances/.tmp/mcdev-XXXXXX")"
    log "creating Prism instance '$INSTANCE_ID'"
  fi
  mkdir -p "$target/minecraft"

  # Components follow pack.toml every time, so a loader bump needs no manual step.
  python3 -I - "$target/mmc-pack.json" "$mc" "$neo" <<'PY'
import json, sys
path, mc, neo = sys.argv[1:4]
json.dump({"formatVersion": 1, "components": [
    {"uid": "net.minecraft", "version": mc, "important": True},
    {"uid": "net.neoforged", "version": neo},
]}, open(path, "w"), indent=4)
PY

  local cfg="$target/instance.cfg"
  if [ ! -f "$cfg" ]; then
    cat > "$cfg" <<EOF
[General]
ConfigVersion=1.3
InstanceType=OneSix
iconKey=default
name=$INSTANCE_ID
notes=Generated by tools/local/mcdev.sh. Safe to delete; recreated on next 'mcdev up'.
EOF
  fi
  set_cfg "$cfg" OverrideCommands true
  set_cfg "$cfg" PreLaunchCommand "\"\\\"\$INST_JAVA\\\" -jar packwiz-installer-bootstrap.jar -g -s client $PACK_URL\""
  set_cfg "$cfg" OverrideMemory true
  set_cfg "$cfg" MaxMemAlloc "$MEM_MAX"
  set_cfg "$cfg" MinMemAlloc "$MEM_MIN"
  set_cfg "$cfg" OverrideJavaLocation true
  set_cfg "$cfg" JavaPath "$java"
  set_cfg "$cfg" AutomaticJava true

  ensure_installer
  cp -f "$INSTALLER_JAR" "$target/minecraft/packwiz-installer-bootstrap.jar"
  if [ "$fresh" = 1 ]; then mv "$target" "$INSTANCE_DIR"; fi
}

start_server() {
  need python3
  if ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN; then
    die "port $PORT is already in use (set MCDEV_PORT to use another)"
  fi
  mkdir -p "$CACHE_DIR"
  python3 -I -m http.server "$PORT" --bind 127.0.0.1 --directory "$PACK_DIR" \
    >"$CACHE_DIR/server.log" 2>&1 &
  SERVER_PID=$!
  trap stop_server EXIT INT TERM
  for _ in $(seq 1 30); do
    curl -fs "$PACK_URL" -o /dev/null && { log "serving $PACK_DIR at $PACK_URL"; return; }
    sleep 0.2
  done
  die "local server did not start; see $CACHE_DIR/server.log"
}

stop_server() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
    log "local server stopped"
  fi
  SERVER_PID=""
}

# Run the installer in the instance dir. Mods CurseForge won't serve through its API are
# taken from tools/local/manual/ when present; otherwise we stop with the exact URL.
#   run_installer [dir] [side] [quiet]   defaults: the dev instance, client, verbose
run_installer() {
  local dir="${1:-$MC_DIR}" side="${2:-client}" quiet="${3:-0}"
  local java out pass rc copied missing
  java="$(prism_java)"
  out="$CACHE_DIR/install-$side.log"
  mkdir -p "$MANUAL_DIR" "$dir"
  ensure_installer
  cp -f "$INSTALLER_JAR" "$dir/packwiz-installer-bootstrap.jar"
  for pass in 1 2 3; do
    log "running packwiz-installer ($side, pass $pass$([ "$quiet" = 1 ] && echo ', quiet'))"
    set +e
    if [ "$quiet" = 1 ]; then
      (cd "$dir" && "$java" -jar packwiz-installer-bootstrap.jar -g -s "$side" "$PACK_URL") >"$out" 2>&1
      rc=$?
    else
      (cd "$dir" && "$java" -jar packwiz-installer-bootstrap.jar -g -s "$side" "$PACK_URL") 2>&1 | tee "$out"
      rc=${PIPESTATUS[0]}
    fi
    set -e
    copied=0; missing=()
    while IFS= read -r line; do
      local url dest name
      url="$(sed -nE 's#.*Please go to (\[)?(https://www\.curseforge\.com[^]) ]+).*#\2#p' <<<"$line")"
      dest="$(sed -nE 's#.*save this file to (.+)$#\1#p' <<<"$line")"
      [ -n "$dest" ] || continue
      name="$(basename "$dest")"
      if [ -f "$MANUAL_DIR/$name" ]; then
        case "$dest" in /*) ;; *) dest="$dir/$dest" ;; esac
        mkdir -p "$(dirname "$dest")"
        cp -f "$MANUAL_DIR/$name" "$dest"
        log "used manual download: $name"
        copied=1
      else
        missing+=("$name  <-  ${url:-unknown URL}")
      fi
    done < <(grep -F "Please go to" "$out" || true)
    if [ "${#missing[@]}" -gt 0 ]; then
      printf '\033[1;31m[mcdev] manual downloads needed. Save these into %s and re-run:\033[0m\n' "$MANUAL_DIR" >&2
      printf '  %s\n' "${missing[@]}" >&2
      exit 1
    fi
    [ "$copied" = 1 ] && continue
    [ "$rc" = 0 ] || die "packwiz-installer failed (exit $rc); see $out"
    log "pack installed ($side): $(find "$dir/mods" -maxdepth 1 -name '*.jar' 2>/dev/null | wc -l) jars in mods/"
    return 0
  done
  die "installer still needs manual downloads after 3 passes; see $out"
}

# mc-mcp (watdafawx/mc-mcp) is the bridge mod behind the `minecraft` MCP server: it runs an
# MCP endpoint inside the game client (http://127.0.0.1:47860/mcp, loopback only,
# read-only unless `actions = true` in config/mcmcp-common.toml, which mcdev always sets). NeoForge only. It is
# installed into the dev instance only, never into the pack folder, so players never receive it, and
# packwiz-installer leaves unknown jars alone. Sources, in order:
#   1. any mcmcp*.jar in tools/local/manual/ (e.g. your own build)
#   2. the latest release jar for this Minecraft version, downloaded and checked against the
#      SHA-256 GitHub records for the asset by fetch_mcp.py
# Its spark_* tools need the spark profiler, so fetch_spark.py makes sure a spark jar is in
# the instance (the pack's own copy counts; otherwise Modrinth, SHA-512 verified).
# MCDEV_REQUIRE_BRIDGE=1 turns "no applicable build" into an error; MCDEV_MCP_TAG pins a release.
# Dev-only game options (GUI scale, FPS cap, no pause on focus loss, ...) from
# tools/local/defaults/. Layers, later wins: options.txt < <pack>/options.txt < local.txt
# (gitignored). Only the keys they name are set, on every up/sync, so test runs start the same;
# MCDEV_KEEP_OPTIONS=1 skips this. They never reach the pack, so players are unaffected.
apply_options() {
  [ "${MCDEV_KEEP_OPTIONS:-0}" = 1 ] && return 0
  local d="$TOOL_DIR/defaults" layers=() f out base="-"
  for f in "$d/options.txt" "$d/$PACK/options.txt" "$d/local.txt"; do [ -f "$f" ] && layers+=("$f"); done
  [ "${#layers[@]}" -gt 0 ] || return 0
  [ -f "$PACK_DIR/config/defaultoptions/options.txt" ] && base="$PACK_DIR/config/defaultoptions/options.txt"
  out="$(python3 -I "$TOOL_DIR/apply_options.py" "$MC_DIR/options.txt" "$base" "${layers[@]}")" || die "could not apply dev options"
  if [ -n "$out" ]; then log "dev options applied:"; printf '%s\n' "$out" | sed 's/^/           /'; fi
}

# Make sure `[features] actions = true` in the dev instance's mc-mcp config. The mod creates
# the file on first start, so a missing file is seeded with just that key (the mod fills in
# every other default); an existing one is edited in place and keeps its other settings.
enable_bridge_actions() {
  local cfg="$MC_DIR/config/mcmcp-common.toml"
  mkdir -p "$MC_DIR/config"
  if [ ! -f "$cfg" ]; then
    printf '[features]\n\tactions = true\n' > "$cfg"
  elif grep -Eq '^[[:space:]]*actions[[:space:]]*=' "$cfg"; then
    sed -i -E 's/^([[:space:]]*actions[[:space:]]*=[[:space:]]*)false/\1true/' "$cfg"
  elif grep -q '^\[features\]' "$cfg"; then
    sed -i -E '/^\[features\]/a\\tactions = true' "$cfg"
  else
    printf '\n[features]\n\tactions = true\n' >> "$cfg"
  fi
}

ensure_bridge() {
  local mc loader="" l jar="" spark=""
  mc="$(pack_get versions minecraft)"
  for l in neoforge fabric quilt; do
    if python3 -I -c 'import sys,tomllib;sys.exit(0 if sys.argv[2] in tomllib.load(open(sys.argv[1],"rb"))["versions"] else 1)' \
         "$PACK_DIR/pack.toml" "$l"; then loader="$l"; break; fi
  done
  mkdir -p "$MC_DIR/mods" "$SHARED_CACHE"
  # Older bridges (aomarai/minecraft-mcp, DebugBridge) and earlier mc-mcp builds are replaced.
  rm -f "$MC_DIR"/mods/minecraft-mcp-*.jar "$MC_DIR"/mods/debugbridge-*.jar "$MC_DIR"/mods/mcmcp-*.jar
  jar="$(ls "$MANUAL_DIR"/mcmcp*.jar 2>/dev/null | sort -V | tail -1 || true)"
  if [ -z "$jar" ] && [ -n "$loader" ]; then
    jar="$(python3 -I "$TOOL_DIR/fetch_mcp.py" "$mc" "$loader" "$SHARED_CACHE")" || jar=""
  fi
  if [ -n "$jar" ]; then
    cp -f "$jar" "$MC_DIR/mods/$(basename "$jar")"
    # Action tools (click, key, screen navigation, teleport, config_set) are always on in the
    # dev instance, which is a throwaway test game. run_command stays off (actionsCommands).
    enable_bridge_actions
    # The bridge's spark_* tools need spark; the pack's own copy is used when it ships one.
    if spark="$(python3 -I "$TOOL_DIR/fetch_spark.py" "$mc" "$loader" "$MC_DIR/mods" "$SHARED_CACHE/spark")"; then
      log "MCP bridge enabled: $(basename "$jar") + $spark (actions on; http://127.0.0.1:47860/mcp while the game runs)"
    else
      printf '\033[1;33m[mcdev] spark could not be installed; the bridge'"'"'s spark_* profiling tools will not work.\033[0m\n' >&2
      log "MCP bridge enabled: $(basename "$jar") (actions on; http://127.0.0.1:47860/mcp while the game runs)"
    fi
    return 0
  fi
  printf '\033[1;33m[mcdev] mc-mcp bridge NOT installed for Minecraft %s on %s (NeoForge only).\n' "$mc" "${loader:-an unknown loader}" >&2
  printf '        The `minecraft` MCP server will not connect. Drop a compatible mcmcp*.jar into %s to enable it.\033[0m\n' "$MANUAL_DIR" >&2
  [ "${MCDEV_REQUIRE_BRIDGE:-0}" = 1 ] && die "MCDEV_REQUIRE_BRIDGE=1 and no bridge build available"
  return 0
}

# Dev-only JEI exporter (tools/local/jei-export, mod id questgen_export): dumps what JEI shows so
# questgen can build its graph from it. Installed into the dev instance only, never into a pack.
# NeoForge 1.21.1 only. The jar is built with the Gradle wrapper (JDK 21 is downloaded by
# Gradle) and cached by a hash of the sources under $SHARED_CACHE/jei-export/. If the pack has
# no JEI, one is fetched from Modrinth (fetch_jei.py) into the instance. Failures only warn.
jei_export_hash() {
  (cd "$JEI_EXPORT_SRC" && find . -type f -not -path './build/*' -not -path './.gradle/*' -not -path './run/*' \
     -not -path './.idea/*' | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-16)
}

ensure_jei_export() {
  local mc loader hash dir jar
  mc="$(pack_get versions minecraft)"; loader="$(pack_loader)"
  rm -f "$MC_DIR"/mods/questgen-export-*.jar
  if [ "$loader" != neoforge ] || [ "$mc" != 1.21.1 ]; then
    log "JEI exporter skipped (needs NeoForge 1.21.1; this pack is ${loader:-unknown} $mc)"
    return 0
  fi
  [ -d "$JEI_EXPORT_SRC" ] || { warn "JEI exporter sources missing: $JEI_EXPORT_SRC"; return 0; }
  hash="$(jei_export_hash)" || { warn "could not hash the JEI exporter sources"; return 0; }
  dir="$SHARED_CACHE/jei-export/$hash"
  jar="$(ls "$dir"/questgen-export-*.jar 2>/dev/null | head -1 || true)"
  if [ -z "$jar" ]; then
    log "building the JEI exporter (first build downloads Gradle, JDK 21 and the Minecraft sources; can take minutes)"
    mkdir -p "$dir"
    if (cd "$JEI_EXPORT_SRC" && ./gradlew build --no-daemon -q) >"$dir/build.log" 2>&1; then
      cp -f "$JEI_EXPORT_SRC"/build/libs/questgen-export-*.jar "$dir/" 2>/dev/null || true
      jar="$(ls "$dir"/questgen-export-*.jar 2>/dev/null | head -1 || true)"
    fi
    if [ -z "$jar" ]; then
      cp -f "$dir/build.log" "$SHARED_CACHE/jei-export/build-failed.log" 2>/dev/null || true
      rm -rf "$dir"
      warn "JEI exporter build failed (see $SHARED_CACHE/jei-export/build-failed.log); export-recipes is unavailable"
      return 0
    fi
  fi
  mkdir -p "$MC_DIR/mods"
  cp -f "$jar" "$MC_DIR/mods/$(basename "$jar")"
  local jei
  if jei="$(python3 -I "$TOOL_DIR/fetch_jei.py" "$mc" "$loader" "$MC_DIR/mods" "$SHARED_CACHE/jei")"; then
    log "JEI exporter enabled: $(basename "$jar") + $jei"
  else
    warn "JEI could not be installed; the exporter needs JEI to run."
    log "JEI exporter enabled: $(basename "$jar") (without JEI)"
  fi
  return 0
}

# The exporter reads <game dir>/questgen-export.request on launch (and deletes it once the export
# starts). A file, not JVM args: a running Prism keeps instance settings in memory and ignores
# edits to instance.cfg, so per-launch JVM args cannot be set reliably.
request_export() { printf 'export=true\nquit=true\n' >"$MC_DIR/questgen-export.request"; }
clear_export_request() { rm -f "$MC_DIR/questgen-export.request"; }

# export-recipes [--check]
cmd_export_recipes() {
  local check=0 out="$ROOT/quests/.work/$PACK/jei_export" a
  for a in "$@"; do
    case "$a" in
      --check) check=1 ;;
      *) die "usage: mcdev export-recipes [--check]" ;;
    esac
  done
  local mc loader
  mc="$(pack_get versions minecraft)"; loader="$(pack_loader)"
  if [ "$loader" != neoforge ] || [ "$mc" != 1.21.1 ]; then
    die "export-recipes needs a NeoForge 1.21.1 pack (this is ${loader:-unknown} $mc). Use the offline jar scanner instead (pack_graph.py without a JEI export)."
  fi
  if [ "$check" = 1 ]; then
    python3 -I "$TOOL_DIR/export_check.py" "$out" "$MC_DIR/mods"
    return $?
  fi
  bridge_busy_check
  refresh_pack; ensure_instance; start_server; run_installer; ensure_bridge; ensure_jei_export; apply_options
  ls "$MC_DIR"/mods/questgen-export-*.jar >/dev/null 2>&1 || die "the JEI exporter is not installed (build failed above); cannot export"
  ls "$MC_DIR"/mods/jei-*.jar >/dev/null 2>&1 || die "JEI is not installed in the dev instance; cannot export"

  # The mod empties this folder itself, but a stale 'done' must not end the wait early.
  rm -rf "$MC_DIR/questgen-export"
  EXTRA_PRISM_ARGS=()
  local world="${MCDEV_EXPORT_WORLD:-questgen}"
  if [ -f "$MC_DIR/saves/$world/level.dat" ]; then
    EXTRA_PRISM_ARGS=(-w "$world")
    log "joining the '$world' world via Prism quick-play"
  else
    warn "no 'questgen' world in the dev instance: when the game opens, create or join any singleplayer world (name it 'questgen' to be auto-joined next time). The export starts a few seconds after you are in."
  fi
  trap 'clear_export_request; stop_server' EXIT INT TERM
  request_export
  local timeout="${MCDEV_EXPORT_TIMEOUT:-3600}" waited=0 pid
  ( launch_game ) &
  pid=$!
  log "waiting for the export to finish (timeout ${timeout}s; the game quits itself when done)"
  while [ ! -f "$MC_DIR/questgen-export/done" ]; do
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    if [ "$waited" -ge "$timeout" ]; then
      clear_export_request
      die "timed out after ${timeout}s without a 'done' marker; the game is still running (close it yourself). Partial output: $MC_DIR/questgen-export"
    fi
    sleep 5; waited=$((waited + 5))
  done
  # Let the game exit on its own (questgen.quit); the instance config is restored once it is gone.
  for _ in $(seq 1 24); do kill -0 "$pid" 2>/dev/null || break; sleep 5; done
  if kill -0 "$pid" 2>/dev/null; then warn "export finished but the game is still open; close it when you like"; fi
  clear_export_request
  [ -f "$MC_DIR/questgen-export/done" ] || die "the game exited without a 'done' marker; see $MC_DIR/logs/latest.log (grep questgen-export)"
  rm -rf "$out"; mkdir -p "$(dirname "$out")"
  cp -rf "$MC_DIR/questgen-export" "$out"
  log "export copied to $out"
  python3 -I -c '
import json, sys
m = json.load(open(sys.argv[1] + "/meta.json"))
print("           counts:", json.dumps(m.get("counts")), "errors:", m.get("errors"))' "$out" || true
}

# Prism only scans its instance list at startup and on folder changes. If it says the
# instance doesn't exist, rename the folder out and back so a running Prism rescans.
prism_rescan() {
  log "asking Prism to rescan its instances"
  mv "$INSTANCE_DIR" "$INSTANCE_DIR.mcdev-rescan"
  sleep 3
  mv "$INSTANCE_DIR.mcdev-rescan" "$INSTANCE_DIR"
  sleep 3
}

prism_unknown_count() {
  grep -c "\"$INSTANCE_ID\" resolves to nothing" "$PRISM_DATA/logs/PrismLauncher-0.log" 2>/dev/null || true
}

launch_game() {
  [ -x "$PRISM_BIN" ] || die "Prism not found at $PRISM_BIN (set PRISM_BIN)"
  local args=(-l "$INSTANCE_ID")
  if [ -n "$OFFLINE" ]; then args+=(-o "$OFFLINE"); else args+=(-a "$ACCOUNT"); fi
  args+=("${EXTRA_PRISM_ARGS[@]+"${EXTRA_PRISM_ARGS[@]}"}")
  local attempt before ppid seen waited
  for attempt in 1 2; do
    before="$(prism_unknown_count)"
    log "launching '$INSTANCE_ID' ${OFFLINE:+offline as $OFFLINE}${OFFLINE:-with account $ACCOUNT}"
    "$PRISM_BIN" "${args[@]}" >"$CACHE_DIR/prism.log" 2>&1 &
    ppid=$!; seen=0; waited=0
    while true; do
      # The game is the java process whose command line mentions the instance folder.
      if pgrep -f "^[^ ]*java .*instances/$INSTANCE_ID/" >/dev/null 2>&1; then seen=1
      elif [ "$seen" = 1 ]; then break; fi
      if [ "$seen" = 0 ] && [ "$(prism_unknown_count)" -gt "$before" ]; then
        [ "$attempt" = 1 ] || die "Prism cannot find instance '$INSTANCE_ID' even after a rescan"
        wait "$ppid" 2>/dev/null || true
        prism_rescan
        continue 2
      fi
      if [ "$seen" = 0 ] && [ "$waited" -gt 900 ]; then
        die "timed out waiting for the game to start; see $CACHE_DIR/prism.log"
      fi
      sleep 3; waited=$((waited + 3))
    done
    break
  done
  log "game exited"
  python3 -I "$TOOL_DIR/scanlog.py" "$MC_DIR" || log "log scan found problems (see above)"
  return 0
}

cmd_logs() { python3 -I "$TOOL_DIR/scanlog.py" "${1:-$MC_DIR}"; }

cmd_report() {
  local output="${1:-$ROOT/pack-report-${PACK}.html}"
  [ "$#" -le 1 ] || die "usage: mcdev report [file.html]"
  python3 -I "$TOOL_DIR/pack_report_builder.py" "$PACK_DIR" -o "$output"
}

# Fresh, never-launched installs for both sides, verified against index.toml. Hashes can
# only be trusted on directories the game has not run in (mods rewrite their own configs),
# so these live under tools/local/.cache/check/ and are reused incrementally.
cmd_check() {
  local rc=0
  refresh_pack; start_server
  run_installer "$CACHE_DIR/check/client" client 1
  python3 -I "$TOOL_DIR/verify.py" "$PACK_DIR" "$CACHE_DIR/check/client" client || rc=1
  run_installer "$CACHE_DIR/check/server" server 1
  python3 -I "$TOOL_DIR/verify.py" "$PACK_DIR" "$CACHE_DIR/check/server" server || rc=1
  if [ "$rc" = 0 ]; then log "check PASSED"; else log "check FAILED"; fi
  return "$rc"
}

# Exercise the update loop on a scratch COPY of the pack (the repo is never modified):
# install, then remove a mod, add a mod, change a config and bump the version, and
# confirm the installer applies exactly that.
cmd_update_test() {
  local work="$CACHE_DIR/update-test" pass=0 fail=0 pw
  pw="$(find_packwiz)"
  rm -rf "$work"; mkdir -p "$work"
  cp -r "$PACK_DIR" "$work/pack"
  PACK_DIR="$work/pack"; PORT="${MCDEV_TEST_PORT:-8124}"; PACK_URL="http://127.0.0.1:$PORT/pack.toml"
  local client="$work/client"
  vq() { python3 -I "$TOOL_DIR/verify.py" "$@" >/dev/null; }
  check() { # check <description> <command...>
    local d="$1"; shift
    if "$@"; then pass=$((pass + 1)); log "  PASS  $d"; else fail=$((fail + 1)); printf '\033[1;31m[mcdev]   FAIL  %s\033[0m\n' "$d"; fi
  }

  refresh_pack; start_server
  log "baseline install"
  run_installer "$client" client 1
  check "baseline verifies against the index" vq "$PACK_DIR" "$client" client

  # pick a removal target, remembering the file it installed
  local rm_stem rm_file
  read -r rm_stem rm_file < <(python3 -I - "$PACK_DIR" <<'PYEND'
import sys, tomllib
from pathlib import Path
pack = Path(sys.argv[1])
for p in sorted((pack / "mods").glob("*.pw.toml")):
    m = tomllib.loads(p.read_text(encoding="utf-8"))
    if m.get("side", "both") in ("both", "client") and "'" not in m["filename"] and " " not in m["filename"]:
        print(p.name[:-len(".pw.toml")], m["filename"])
        break
PYEND
)
  local before after added_stem="" cand
  before="$(cd "$PACK_DIR" && ls mods/*.pw.toml)"
  log "mutating the scratch pack: remove '$rm_stem', add a mod, edit a config, bump version"
  (cd "$PACK_DIR" && "$pw" remove -y "$rm_stem" >/dev/null 2>&1) || die "packwiz remove failed for $rm_stem"
  for cand in dynamic-fps carry-on inventory-sorting; do
    if (cd "$PACK_DIR" && "$pw" modrinth add "$cand" -y >/dev/null 2>&1); then added_stem="$cand"; break; fi
  done
  after="$(cd "$PACK_DIR" && ls mods/*.pw.toml)"
  local added_files
  added_files="$(comm -13 <(echo "$before") <(echo "$after") | grep -v "^$rm_stem" || true)"
  local cfg="config/mcdev-update-test.toml"
  printf '# mcdev update test\nmarker = "%s"\n' "$$" > "$PACK_DIR/$cfg"
  sed -i -E 's/^version = ".*"/version = "1.0.0-updatetest"/' "$PACK_DIR/pack.toml"
  refresh_pack

  log "second install (the update)"
  run_installer "$client" client 1
  check "removed mod file is gone ($rm_file)" test ! -e "$client/mods/$rm_file"
  check "a mod was added ($added_stem)" test -n "$added_files"
  local f
  for f in $added_files; do
    local fname
    fname="$(python3 -I -c 'import sys,tomllib;print(tomllib.load(open(sys.argv[1],"rb"))["filename"])' "$PACK_DIR/$f")"
    check "added file is installed ($fname)" test -e "$client/mods/$fname"
  done
  check "new config file was installed" grep -q "marker = \"$$\"" "$client/$cfg"
  check "installed state verifies against the new index" vq "$PACK_DIR" "$client" client
  log "update test: $pass passed, $fail failed (scratch copy kept in $work)"
  [ "$fail" = 0 ]
}

cmd_status() {
  log "pack id:   $PACK ($PACK_DIR)"
  log "pack:      $(pack_get name) $(pack_get version)"
  log "minecraft: $(pack_get versions minecraft)   neoforge: $(pack_get versions neoforge)"
  log "mods:      $(find "$PACK_DIR/mods" -name '*.pw.toml' 2>/dev/null | wc -l) in pack, $(find "$MC_DIR/mods" -maxdepth 1 -name '*.jar' 2>/dev/null | wc -l) installed"
  log "instance:  $INSTANCE_DIR $([ -d "$INSTANCE_DIR" ] && echo '(exists)' || echo '(not created yet)')"
  log "url:       $PACK_URL"
  log "account:   ${OFFLINE:+offline $OFFLINE}${OFFLINE:-$ACCOUNT}   memory: ${MEM_MIN}-${MEM_MAX} MB"
  if ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN; then log "port $PORT: in use"; else log "port $PORT: free"; fi
  ls "$MANUAL_DIR" 2>/dev/null | sed 's/^/  manual: /' || true
}

cmd_reset() {
  [ -d "$MC_DIR" ] || { log "nothing to reset"; return; }
  case "$INSTANCE_DIR" in "$PRISM_DATA/instances/"?*) ;; *) die "refusing to delete outside Prism instances: $INSTANCE_DIR" ;; esac
  if [ "${1:-}" != "-y" ]; then
    printf 'Delete %s (mods, configs, saves)? [y/N] ' "$MC_DIR"
    read -r ans; [ "$ans" = y ] || { log "cancelled"; return; }
  fi
  rm -rf "$MC_DIR"
  log "deleted $MC_DIR"
}

require_pack() {
  [ -n "$PACK" ] && [ -f "$PACK_DIR/pack.toml" ] && return 0
  if [ -z "$PACK" ]; then
    printf '\033[1;31m[mcdev] more than one pack (or none) in packs/: choose one with --pack <id> or MCDEV_PACK.\033[0m\n' >&2
  else
    printf '\033[1;31m[mcdev] no pack "%s": %s/pack.toml does not exist.\033[0m\n' "$PACK" "$PACK_DIR" >&2
  fi
  cmd_packs >&2 || true
  exit 1
}

# Only one game can hold the MCP bridge port, so refuse to launch a second one.
bridge_busy_check() {
  if (exec 3<>/dev/tcp/127.0.0.1/47860) 2>/dev/null; then
    die "a game with the MCP bridge is already running (port 47860). Close it before launching '$PACK'."
  fi
}

cmd_packs() {
  local d id
  printf '%-14s %-22s %-8s %-8s %-10s %5s  %s\n' PACK NAME VERSION MC NEOFORGE MODS INSTANCE
  for d in "$ROOT"/packs/*/; do
    [ -f "$d/pack.toml" ] || continue
    d="${d%/}"; id="$(basename "$d")"
    python3 -I -c '
import sys, pathlib, tomllib
d = tomllib.load(open(sys.argv[1] + "/pack.toml", "rb")); v = d.get("versions", {})
mods = len(list(pathlib.Path(sys.argv[1], "mods").glob("*.pw.toml")))
print("%-14s %-22s %-8s %-8s %-10s %5d  %s" % (sys.argv[2] + ("*" if sys.argv[2] == sys.argv[3] else ""), d.get("name", "?")[:22],
      d.get("version", "?"), v.get("minecraft", "?"), v.get("neoforge", v.get("fabric", v.get("quilt", "?"))), mods, sys.argv[2] + "-dev"))
' "$d" "$id" "$PACK"
  done
  echo "(* = selected pack; choose another with: mcdev --pack <id> <command>)"
}

# Create packs/<id>/ with packwiz init. Minecraft and NeoForge default to those of --from <id>,
# or of the selected/only pack.
cmd_new_pack() {
  local id="${1:-}" name="" mc="" nf="" from="$PACK"
  [ -n "$id" ] || die "usage: mcdev new-pack <id> [--name N] [--mc V] [--neoforge V] [--from <id>]"
  [[ "$id" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid pack id '$id' (lowercase letters, digits, - and _)"
  shift
  while [ $# -gt 0 ]; do
    case "$1" in
      --name) name="${2:?--name needs a value}"; shift 2 ;;
      --mc) mc="${2:?--mc needs a value}"; shift 2 ;;
      --neoforge) nf="${2:?--neoforge needs a value}"; shift 2 ;;
      --from) from="${2:?--from needs a pack id}"; shift 2 ;;
      *) die "unknown option: $1" ;;
    esac
  done
  local dest="$ROOT/packs/$id"
  [ ! -e "$dest" ] || die "$dest already exists"
  local base="$ROOT/packs/$from/pack.toml"; [ -n "$from" ] || base=/nonexistent
  if [ -z "$mc" ] && [ -f "$base" ]; then mc="$(python3 -I -c 'import sys,tomllib;print(tomllib.load(open(sys.argv[1],"rb"))["versions"]["minecraft"])' "$base")"; fi
  if [ -z "$nf" ] && [ -f "$base" ]; then nf="$(python3 -I -c 'import sys,tomllib;print(tomllib.load(open(sys.argv[1],"rb"))["versions"].get("neoforge",""))' "$base")"; fi
  [ -n "$mc" ] && [ -n "$nf" ] || die "give --mc and --neoforge (or --from <id> to copy them from a pack)"
  mkdir -p "$dest"
  (cd "$dest" && "$(find_packwiz)" init --name "${name:-$id}" --version 1.0.0 \
      --mc-version "$mc" --modloader neoforge --neoforge-version "$nf" -y >/dev/null) \
    || { rm -rf "$dest"; die "packwiz init failed"; }
  # Exports land in the pack root; ignore only those, never resource-pack or datapack zips in subfolders.
  printf '# Exported archives (packwiz curseforge/modrinth export)\n/*.zip\n*.mrpack\n' > "$dest/.gitignore"
  (cd "$dest" && "$(find_packwiz)" refresh >/dev/null)
  log "created $dest (Minecraft $mc, NeoForge $nf)"
  log "next: cd packs/$id && packwiz modrinth add <mod>;  then: tools/local/mcdev.sh --pack $id up"
  log "CI picks up packs/$id automatically (.github/scripts/list-packs.sh)"
}

main() {
  need curl; need python3; need ss
  local cmd="${1:-}"; shift || true
  case "$cmd" in
    packs)  cmd_packs ;;
    new-pack) cmd_new_pack "$@" ;;
    up)     require_pack; bridge_busy_check; refresh_pack; ensure_instance; start_server; run_installer; ensure_bridge; ensure_jei_export; apply_options; launch_game ;;
    sync)   require_pack; refresh_pack; ensure_instance; start_server; run_installer; ensure_bridge; ensure_jei_export; apply_options ;;
    check)  require_pack; cmd_check ;;
    update-test) require_pack; cmd_update_test ;;
    logs)   cmd_logs "$@" ;;
    report) require_pack; cmd_report "$@" ;;
    export-recipes) require_pack; cmd_export_recipes "$@" ;;
    status) require_pack; cmd_status ;;
    reset)  cmd_reset "$@" ;;
    *)      sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; [ -z "$cmd" ] || exit 2 ;;
  esac
}

main "$@"
