#!/usr/bin/env bash
# mcdev: launch a modpack locally, in a dedicated Prism instance.
#
#   mcdev [-p|--pack <id>] <command>   (pack = a folder in packs/; optional when there is only one)
#
# Packs are either packwiz (pack.toml) or Riven (riven.json); one backend per pack. Project layouts:
# <root>/packs/<id>/<marker> (several packs) or <root>/<marker> (one pack, id = folder name). The root
# is MCDEV_ROOT, else the nearest folder up from the current one that has either.
#
#   mcdev packs        list the packs, their backend and the detected versions
#   mcdev new-pack <id> [--format packwiz|riven] [--name N] [--mc V] [--neoforge V] [--from <id>]
#                      create packs/<id>/; prompts for the backend when --format is omitted (non-
#                      interactive runs must pass --format)
#   mcdev up           install/refresh the pack, sync, launch the game
#   mcdev sync         install/refresh only (no launch)
#   mcdev status       show backend, pack, instance and server info
#   mcdev reset        delete the pack's Prism instance game directory (asks first; -y skips)
#   mcdev check        fresh client+server installs, verified against index.toml (packwiz) or
#                      riven.json (Riven: `riven check` plus hash/side checks)
#   mcdev update-test  remove/add/config/version-bump on a scratch copy; confirm the diff applies
#   mcdev test [--pull] [--new]   Riven packs only: build and play in Riven's own test instance
#                      (_dev-<id>, Riven account/settings; no bridge); --pull copies configs back
#   mcdev logs [dir]   summarise latest.log and any recent crash report
#   mcdev report [file.html]   build an HTML report for the selected pack (default: <MCDEV_HOME>/.cache/packs/<id>/pack-report.html)
#   mcdev clean-work [--keep N] [--stage] [-y]   prune snapshot dirs in <work>/<pack>/ (keeps the newest N, default 2);
#                      --stage also deletes the regenerable staged instance. Never touches jei_export/.
#   mcdev riven-check  packwiz: import a scratch copy and run `riven check`; Riven: `riven check` in the pack
#   mcdev riven-install --dir <game dir> [--side client|server] [-y]   install the pack there with Riven
#   mcdev gui-add [--instance <id>] [--name N] [--groups G] [--own-mods]   add the pack as a lasting
#                      instance in the Riven app (default id: the pack id), installed from
#                      <riven data>/packs/mcdev-<id>.riven
#   mcdev gui-update [--instance <id>] [--now]   re-export the pack to that file; Riven applies it on
#                      the next Play (--now installs it straight away)
#   mcdev export-recipes [--check] [--native]   launch the game once with the JEI exporter, copy the result to
#                      <work>/<pack>/jei_export/ (NeoForge 1.21.1 only); --check: fresh/stale/missing, no launch
#                      --native (Riven): export through `riven test` and its _dev-<id> instance instead of Prism
#
# packwiz packs install with packwiz-installer into the Prism instance <id>-dev.
# Riven packs export with `riven export riven` and install with `riven install` into <id>-riven.
# --via riven (up/sync for a packwiz pack) imports the pack into a scratch Riven project and installs
#   into <id>-riven instead (the two installers never share a folder).
# Only one game can run at a time (the MCP bridge port is fixed).
# Environment overrides: MCDEV_PACK, MCDEV_INSTANCE, MCDEV_ACCOUNT, MCDEV_OFFLINE, MCDEV_PORT,
# MCDEV_MEM_MAX, MCDEV_MEM_MIN, MCDEV_REQUIRE_BRIDGE, MCDEV_KEEP_OPTIONS, MCDEV_RIVEN_DATA (Riven app
# data folder), MCDEV_GUI_INSTANCE (gui-add/gui-update instance id), PRISM_BIN, PRISM_DATA
# (or put them in <MCDEV_HOME>/local.env; MCDEV_LOCAL_ENV names another file).
# MCDEV_HOME: per-project state (download cache, manual/ jars, local.env, defaults/ option overrides),
#   default <root>/.mcdev. MCDEV_WORK_DIR: quest-tool scratch, default <root>/quests/.work.
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # this skill: scripts/ and assets/
TOOL_DIR="$SKILL_DIR/scripts"
ASSET_DIR="$SKILL_DIR/assets"

find_root() { # nearest folder up from $PWD holding packs/*/pack.toml|riven.json or pack.toml|riven.json
  local d="$PWD" f
  while :; do
    for f in "$d"/packs/*/pack.toml "$d"/packs/*/riven.json; do [ -f "$f" ] && { echo "$d"; return 0; }; done
    [ -f "$d/pack.toml" ] || [ -f "$d/riven.json" ] && { echo "$d"; return 0; }
    [ "$d" = / ] && return 1
    d="$(dirname "$d")"
  done
}
ROOT="${MCDEV_ROOT:-$(find_root || true)}"
[ -n "$ROOT" ] || { echo "mcdev: no pack here (no packs/*/pack.toml|riven.json or pack.toml|riven.json up from $PWD); set MCDEV_ROOT" >&2; exit 1; }
ROOT="$(cd "$ROOT" && pwd)"
MCDEV_HOME="${MCDEV_HOME:-$ROOT/.mcdev}"
SHARED_CACHE="$MCDEV_HOME/.cache"    # downloads shared by every pack (installer, mc-mcp, spark)
MANUAL_DIR="$MCDEV_HOME/manual"      # hand-downloaded jars for any pack

# Personal settings (Prism account, paths, memory) live in <MCDEV_HOME>/local.env (keep it out of
# git; KEY=value lines, see assets/local.env.example). Variables already set in the environment win.
LOCAL_ENV="${MCDEV_LOCAL_ENV:-$MCDEV_HOME/local.env}"
if [ -f "$LOCAL_ENV" ]; then
  while IFS= read -r _line || [ -n "$_line" ]; do
    case "$_line" in ''|'#'*) continue ;; esac
    _key="${_line%%=*}"; _val="${_line#*=}"
    [[ "$_key" =~ ^(MCDEV_[A-Z_]+|PRISM_BIN|PRISM_DATA)$ ]] || { echo "mcdev: ignoring '$_key' in $LOCAL_ENV" >&2; continue; }
    _val="${_val%\"}"; _val="${_val#\"}"
    [ -n "${!_key+x}" ] || export "$_key=${_val/#\~/$HOME}"
  done < "$LOCAL_ENV"
fi

# -p/--pack may appear anywhere before or after the command.
PACK="${MCDEV_PACK:-}"
VIA="${MCDEV_VIA:-packwiz}"   # installer for up/sync: packwiz (default) or riven
VIA_EXPLICIT=0; [ -n "${MCDEV_VIA:-}" ] && VIA_EXPLICIT=1
_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    -p|--pack) [ $# -ge 2 ] || { echo "mcdev: $1 needs a pack id" >&2; exit 2; }; PACK="$2"; shift 2 ;;
    --pack=*)  PACK="${1#*=}"; shift ;;
    --via)     [ $# -ge 2 ] || { echo "mcdev: --via needs packwiz or riven" >&2; exit 2; }; VIA="$2"; VIA_EXPLICIT=1; shift 2 ;;
    --via=*)   VIA="${1#*=}"; VIA_EXPLICIT=1; shift ;;
    *)         _args+=("$1"); shift ;;
  esac
done
set -- "${_args[@]+"${_args[@]}"}"
case "$VIA" in packwiz|riven) ;; *) echo "mcdev: --via must be packwiz or riven, not '$VIA'" >&2; exit 2 ;; esac
[ -z "$PACK" ] || [[ "$PACK" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "mcdev: invalid pack id '$PACK' (use lowercase letters, digits, - and _)" >&2; exit 2; }

# Single-pack layout: <root>/pack.toml or <root>/riven.json is the pack, its id is the folder name.
# Multi-pack layout, no --pack: use the only pack in packs/, if there is exactly one. Otherwise
# PACK stays empty and every command that needs a pack stops in require_pack with the list.
SINGLE_PACK=""
if [ -f "$ROOT/pack.toml" ] || [ -f "$ROOT/riven.json" ]; then
  SINGLE_PACK="$(basename "$ROOT" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9_\n-' '-')"
  [ -z "$PACK" ] || [ "$PACK" = "$SINGLE_PACK" ] || { echo "mcdev: $ROOT holds a single pack ($SINGLE_PACK), not '$PACK'" >&2; exit 2; }
  PACK="$SINGLE_PACK"
elif [ -z "$PACK" ]; then
  _found=()
  for _d in "$ROOT"/packs/*/; do
    [ -f "$_d/pack.toml" ] || [ -f "$_d/riven.json" ] || continue
    _found+=("$_d")
  done
  if [ "${#_found[@]}" = 1 ]; then PACK="$(basename "${_found[0]%/}")"; fi
fi
if [ -n "$SINGLE_PACK" ]; then PACK_DIR="$ROOT"; else PACK_DIR="$ROOT/packs/${PACK:-_none_}"; fi
WORK_ROOT="${MCDEV_WORK_DIR:-$ROOT/quests/.work}"   # quest-tool scratch (jei_export/, snapshots)
CACHE_DIR="$SHARED_CACHE/packs/${PACK:-_none_}"   # per-pack logs, check and update-test scratch dirs

# ---- backend detection (packwiz: pack.toml, Riven: riven.json; never both) ----
detect_backend() { # <pack dir>; prints packwiz|riven, or nothing when the folder holds neither
  local p="$1" pw=0 rv=0
  [ -f "$p/pack.toml" ] && pw=1
  [ -f "$p/riven.json" ] && rv=1
  if [ "$pw" = 1 ] && [ "$rv" = 1 ]; then
    printf '\033[1;31m[mcdev] %s holds both pack.toml and riven.json; a pack is one backend or the other.\033[0m\n' "$p" >&2
    exit 2
  fi
  if [ "$pw" = 1 ]; then echo packwiz; elif [ "$rv" = 1 ]; then echo riven; fi
}

pack_meta_of() { # <pack dir> <key>: backend, id, name, version, minecraft, loader, loader_version, config_root, mods_dir
  python3 -I - "$1" "$2" <<'PY'
import json, sys, tomllib
from pathlib import Path

d, key = Path(sys.argv[1]), sys.argv[2]
if (d / "pack.toml").is_file():
    p = tomllib.load(open(d / "pack.toml", "rb"))
    v = p.get("versions", {})
    loader = next((l for l in ("neoforge", "forge", "fabric", "quilt") if l in v), "")
    vals = {"backend": "packwiz", "id": d.name, "name": p.get("name", ""),
            "version": p.get("version", ""), "minecraft": v.get("minecraft", ""),
            "loader": loader, "loader_version": v.get(loader, ""),
            "config_root": str(d), "mods_dir": str(d / "mods")}
elif (d / "riven.json").is_file():
    p = json.load(open(d / "riven.json", encoding="utf-8"))
    l = p.get("loader") or {}
    vals = {"backend": "riven", "id": p.get("id", d.name), "name": p.get("name", ""),
            "version": p.get("version", ""), "minecraft": p.get("minecraft", ""),
            "loader": l.get("type", ""), "loader_version": l.get("version", ""),
            "config_root": str(d / "overrides" / "common"), "mods_dir": str(d / "local")}
else:
    sys.exit(1)
print(vals.get(key, ""))
PY
}
pack_meta() { pack_meta_of "$PACK_DIR" "$1"; }

BACKEND="$(detect_backend "$PACK_DIR")"
CONFIG_ROOT=""
[ -n "$BACKEND" ] && CONFIG_ROOT="$(pack_meta config_root)"

uses_packwiz_installer() { [ "$BACKEND" = packwiz ] && [ "$VIA" != riven ]; }

# --via chooses the installer for up/sync. A Riven pack always installs with Riven, and check/
# update-test/export-recipes pick their backend themselves, so a conflicting explicit --via stops.
require_via_ok() {
  if [ "$BACKEND" = riven ] && [ "$VIA_EXPLICIT" = 1 ] && [ "$VIA" = packwiz ]; then
    die "a Riven pack always installs with Riven; drop --via packwiz"
  fi
}
require_no_via_riven() { # $1: command name
  if [ "$VIA_EXPLICIT" = 1 ] && [ "$VIA" = riven ]; then
    die "$1 installs and checks the pack's own backend; --via does not apply (drop --via)"
  fi
}

PRISM_BIN="${PRISM_BIN:-$HOME/Applications/PrismLauncher-Linux-x86_64.AppImage}"
PRISM_DATA="${PRISM_DATA:-$HOME/.local/share/PrismLauncher}"
if [ "$BACKEND" = riven ] || [ "$VIA" = riven ]; then
  INSTANCE_ID="${MCDEV_RIVEN_INSTANCE:-${PACK:-_none_}-riven}"
else
  INSTANCE_ID="${MCDEV_INSTANCE:-${PACK:-_none_}-dev}"
fi
DEV_INSTANCE_ID="${MCDEV_INSTANCE:-${PACK:-_none_}-dev}"   # packwiz-installer's instance (Riven must not touch it)
ACCOUNT="${MCDEV_ACCOUNT:-}"          # Prism account name; empty: Prism's default account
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
JEI_EXPORT_SRC="$ASSET_DIR/jei-export"

log() { printf '\033[1;34m[mcdev]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[mcdev] %s\033[0m\n' "$*" >&2; }
die() { printf '\033[1;31m[mcdev] %s\033[0m\n' "$*" >&2; exit 1; }

need() { command -v "$1" >/dev/null 2>&1 || die "missing required command: $1"; }

pack_get() { # pack_get versions minecraft | versions neoforge | name | version
  case "$*" in
    "versions minecraft") pack_meta minecraft ;;
    "versions neoforge") pack_meta loader_version ;;
    "versions forge"|"versions fabric"|"versions quilt") pack_meta loader_version ;;
    "name") pack_meta name ;;
    "version") pack_meta version ;;
    *) die "pack_get: unsupported key '$*'" ;;
  esac
}

pack_loader() { pack_meta loader; }

find_packwiz() {
  if command -v packwiz >/dev/null 2>&1; then command -v packwiz
  elif [ -x "$HOME/.local/bin/packwiz" ]; then echo "$HOME/.local/bin/packwiz"
  else die "packwiz not found (install it or put it on PATH)"; fi
}

find_riven() {
  command -v riven >/dev/null 2>&1 || die "riven not found (install the CLI or put it on PATH)"
}

prism_java() {
  local j="$PRISM_DATA/java/java-runtime-delta/bin/java"
  if [ -x "$j" ]; then echo "$j"; else command -v java || die "no Java found"; fi
}

refresh_pack() {
  [ "$BACKEND" = packwiz ] || return 0   # Riven packs have no index to refresh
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
  neo="$(pack_get versions neoforge)" || die "the pack has no $([ "$BACKEND" = riven ] && echo Riven || echo pack.toml) NeoForge version"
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

  # Components follow the pack manifest every time, so a loader bump needs no manual step.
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
notes=Generated by mcdev. Safe to delete; recreated on next 'mcdev up'.
EOF
  fi
  if uses_packwiz_installer; then
    set_cfg "$cfg" OverrideCommands true
    set_cfg "$cfg" PreLaunchCommand "\"\\\"\$INST_JAVA\\\" -jar packwiz-installer-bootstrap.jar -g -s client $PACK_URL\""
  else   # Riven installs before launch; no pre-launch step
    set_cfg "$cfg" OverrideCommands false
    set_cfg "$cfg" PreLaunchCommand ""
  fi
  set_cfg "$cfg" OverrideMemory true
  set_cfg "$cfg" MaxMemAlloc "$MEM_MAX"
  set_cfg "$cfg" MinMemAlloc "$MEM_MIN"
  set_cfg "$cfg" OverrideJavaLocation true
  set_cfg "$cfg" JavaPath "$java"
  set_cfg "$cfg" AutomaticJava true

  if uses_packwiz_installer; then
    ensure_installer
    cp -f "$INSTALLER_JAR" "$target/minecraft/packwiz-installer-bootstrap.jar"
  fi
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
# taken from <MCDEV_HOME>/manual/ when present; otherwise we stop with the exact URL.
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
#   1. any mcmcp*.jar in <MCDEV_HOME>/manual/ (e.g. your own build)
#   2. the latest release jar for this Minecraft version, downloaded and checked against the
#      SHA-256 GitHub records for the asset by fetch_mcp.py
# Its spark_* tools need the spark profiler, so fetch_spark.py makes sure a spark jar is in
# the instance (the pack's own copy counts; otherwise Modrinth, SHA-512 verified).
# MCDEV_REQUIRE_BRIDGE=1 turns "no applicable build" into an error; MCDEV_MCP_TAG pins a release.
# Dev-only game options (GUI scale, FPS cap, no pause on focus loss, ...) from
# layers, later wins: assets/defaults/options.txt (this skill) < <MCDEV_HOME>/defaults/options.txt
# < <MCDEV_HOME>/defaults/<pack>/options.txt < <MCDEV_HOME>/defaults/local.txt (personal, keep out of git). Only the keys they name are set, on every up/sync, so test runs start the same;
# MCDEV_KEEP_OPTIONS=1 skips this. They never reach the pack, so players are unaffected.
apply_options() {
  [ "${MCDEV_KEEP_OPTIONS:-0}" = 1 ] && return 0
  local d="$MCDEV_HOME/defaults" layers=() f out base="-"
  for f in "$ASSET_DIR/defaults/options.txt" "$d/options.txt" "$d/$PACK/options.txt" "$d/local.txt"; do [ -f "$f" ] && layers+=("$f"); done
  [ "${#layers[@]}" -gt 0 ] || return 0
  [ -f "$CONFIG_ROOT/config/defaultoptions/options.txt" ] && base="$CONFIG_ROOT/config/defaultoptions/options.txt"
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
  local mc loader jar="" spark=""
  mc="$(pack_get versions minecraft)"
  loader="$(pack_loader)"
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

# Dev-only JEI exporter (assets/jei-export, mod id questgen_export): dumps what JEI shows so
# the quest skills can build their graph from it. Installed into the dev instance only, never into a pack.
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
    # Build in a copy: Gradle writes build/ and .gradle/ next to the sources, and the skill
    # folder must stay clean (it may be read-only or synced elsewhere).
    rm -rf "$dir/src"; mkdir -p "$dir/src"
    (cd "$JEI_EXPORT_SRC" && tar --exclude=./build --exclude=./.gradle --exclude=./run -cf - .) | (cd "$dir/src" && tar -xf -)
    if (cd "$dir/src" && bash ./gradlew build --no-daemon -q) >"$dir/build.log" 2>&1; then
      cp -f "$dir"/src/build/libs/questgen-export-*.jar "$dir/" 2>/dev/null || true
      jar="$(ls "$dir"/questgen-export-*.jar 2>/dev/null | head -1 || true)"
    fi
    rm -rf "$dir/src"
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

# export-recipes [--check] [--native]
# --native (Riven packs): export through Riven's own test instance (`riven test`, _dev-<id>) instead
# of the Prism instance. The exporter (and JEI when the pack lacks it) is added to that instance for
# the run and removed afterwards; Riven keeps files it did not install, so `riven test` leaves them.
# No bridge, no dev options, and no quick-play: the user joins a world when the game opens.
riven_test_dir() { echo "${MCDEV_RIVEN_TEST_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/riven/instances/_dev-$PACK/minecraft}"; }

cmd_export_recipes() {
  local check=0 native=0 out="$WORK_ROOT/$PACK/jei_export" a
  for a in "$@"; do
    case "$a" in
      --check) check=1 ;;
      --native) native=1 ;;
      *) die "usage: mcdev export-recipes [--check] [--native]" ;;
    esac
  done
  local mc loader
  mc="$(pack_get versions minecraft)"; loader="$(pack_loader)"
  if [ "$loader" != neoforge ] || [ "$mc" != 1.21.1 ]; then
    die "export-recipes needs a NeoForge 1.21.1 pack (this is ${loader:-unknown} $mc). Use the offline jar scanner instead (pack_graph.py without a JEI export)."
  fi
  if [ "$native" = 1 ]; then
    [ "$BACKEND" = riven ] || die "--native exports through 'riven test' and needs a Riven pack (riven.json); drop --native for this packwiz pack"
    MC_DIR="$(riven_test_dir)"
  fi
  if [ "$check" = 1 ]; then
    python3 -I "$TOOL_DIR/export_check.py" "$out" "$MC_DIR/mods"
    return $?
  fi
  if [ "$native" = 1 ]; then export_recipes_native "$out"; return; fi
  bridge_busy_check
  if [ "$BACKEND" = riven ]; then
    riven_pack_sync
  else
    refresh_pack; ensure_instance; start_server; run_installer
  fi
  ensure_bridge; ensure_jei_export; apply_options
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
  local pid
  ( launch_game ) &
  pid=$!
  wait_for_export "$pid" 0
  collect_export "$out"
}

# wait_for_export <launcher pid> <native 0|1>: poll for the exporter's 'done' marker. The Prism
# launcher runs as long as the game; `riven test` may return earlier, so in native mode a game
# process using the instance folder also counts as running.
wait_for_export() {
  local pid="$1" native="$2" timeout="${MCDEV_EXPORT_TIMEOUT:-3600}" waited=0 launcher_rc=""
  game_running() {
    kill -0 "$pid" 2>/dev/null && return 0
    [ "$native" = 1 ] && pgrep -f -- "$MC_DIR" >/dev/null 2>&1
  }
  log "waiting for the export to finish (timeout ${timeout}s; the game quits itself when done)"
  while [ ! -f "$MC_DIR/questgen-export/done" ]; do
    if ! game_running; then
      # riven test may return before its game starts: allow a minute, unless it failed outright
      if [ "$native" = 1 ] && [ "$waited" -lt 60 ]; then
        if [ -z "$launcher_rc" ]; then wait "$pid" 2>/dev/null && launcher_rc=0 || launcher_rc=$?; fi
        [ "$launcher_rc" = 0 ] || { warn "riven test exited with $launcher_rc"; break; }
      else
        break
      fi
    fi
    if [ "$waited" -ge "$timeout" ]; then
      clear_export_request
      die "timed out after ${timeout}s without a 'done' marker; the game is still running (close it yourself). Partial output: $MC_DIR/questgen-export"
    fi
    sleep 5; waited=$((waited + 5))
  done
  # Let the game exit on its own (questgen.quit); the instance config is restored once it is gone.
  for _ in $(seq 1 24); do game_running || break; sleep 5; done
  if game_running; then warn "export finished but the game is still open; close it when you like"; fi
  clear_export_request
  [ -f "$MC_DIR/questgen-export/done" ] || die "the game exited without a 'done' marker; see $MC_DIR/logs/latest.log (grep questgen-export)"
}

export_recipes_native() {
  local out="$1"
  need riven
  if ! (cd "$PACK_DIR" && riven test --help) >/dev/null 2>&1; then
    die "this riven has no 'test' command; use 'mcdev export-recipes' (Prism <id>-riven) instead"
  fi
  [ -d "$MC_DIR/mods" ] || die "Riven's test instance does not exist yet ($MC_DIR): run 'mcdev test --pack $PACK' once, then export"
  # jars this run adds (the exporter, and JEI when the pack lacks it); removed again afterwards
  local before added=""
  before="$(ls "$MC_DIR/mods" | LC_ALL=C sort)"
  ensure_jei_export
  added="$(comm -13 <(printf '%s\n' "$before") <(ls "$MC_DIR/mods" | LC_ALL=C sort))"
  remove_added() {
    local f
    while IFS= read -r f; do [ -n "$f" ] && rm -f "$MC_DIR/mods/$f"; done <<< "$added"
    rm -f "$MC_DIR"/mods/questgen-export-*.jar
  }
  trap 'clear_export_request; remove_added' EXIT INT TERM
  ls "$MC_DIR"/mods/questgen-export-*.jar >/dev/null 2>&1 || die "the JEI exporter is not installed (build failed above); cannot export"
  ls "$MC_DIR"/mods/jei-*.jar >/dev/null 2>&1 || die "JEI is not in Riven's test instance; cannot export"
  rm -rf "$MC_DIR/questgen-export"
  warn "riven test has no quick-play: when the game opens, create or join any singleplayer world. The export starts a few seconds after you are in."
  request_export
  log "riven test: Riven builds the pack, installs it into _dev-$PACK (keeping the exporter) and launches it"
  local pid
  ( cd "$PACK_DIR" && riven test ) &
  pid=$!
  wait_for_export "$pid" 1
  collect_export "$out"
  remove_added; trap - EXIT INT TERM
  log "removed the exporter$( [ "$(printf '%s' "$added" | grep -c .)" -gt 1 ] && echo ' and the fetched JEI') from Riven's test instance"
}

collect_export() {
  local out="$1"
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
  if [ -n "$OFFLINE" ]; then args+=(-o "$OFFLINE"); elif [ -n "$ACCOUNT" ]; then args+=(-a "$ACCOUNT"); fi
  args+=("${EXTRA_PRISM_ARGS[@]+"${EXTRA_PRISM_ARGS[@]}"}")
  local attempt before ppid seen waited
  for attempt in 1 2; do
    before="$(prism_unknown_count)"
    log "launching '$INSTANCE_ID' ${OFFLINE:+offline as $OFFLINE}${OFFLINE:-with account ${ACCOUNT:-(Prism default)}}"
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
  local output="${1:-$CACHE_DIR/pack-report.html}"
  [ "$#" -le 1 ] || die "usage: mcdev report [file.html]"
  if [ "$BACKEND" = riven ]; then
    # mod list and metadata come from riven.json; the dev instance's mods/ only feeds item icons
    # (it also holds dev-only jars: mc-mcp bridge, questgen-export, spark/JEI)
    local mods_args=()
    [ -d "$MC_DIR/mods" ] && mods_args=(--mods-dir "$MC_DIR/mods")
    python3 -I "$TOOL_DIR/pack_report_builder.py" "$PACK_DIR" --source-type riven ${mods_args[@]+"${mods_args[@]}"} -o "$output"
  else
    python3 -I "$TOOL_DIR/pack_report_builder.py" "$PACK_DIR" -o "$output"
  fi
}

# Fresh, never-launched installs for both sides, verified against the pack: index.toml for packwiz,
# riven.json for Riven. Hashes can only be trusted on directories the game has not run in (mods
# rewrite their own configs), so these live under <MCDEV_HOME>/.cache/packs/<id>/check/ and are
# reused incrementally.
cmd_check() {
  if [ "$BACKEND" = riven ]; then cmd_check_riven; return; fi
  local rc=0
  refresh_pack; start_server
  run_installer "$CACHE_DIR/check/client" client 1
  python3 -I "$TOOL_DIR/verify.py" "$PACK_DIR" "$CACHE_DIR/check/client" client || rc=1
  run_installer "$CACHE_DIR/check/server" server 1
  python3 -I "$TOOL_DIR/verify.py" "$PACK_DIR" "$CACHE_DIR/check/server" server || rc=1
  if [ "$rc" = 0 ]; then log "check PASSED"; else log "check FAILED"; fi
  return "$rc"
}

# Riven's own test path: build the project, install it into Riven's test instance (_dev-<id>) and
# launch with Riven's account/settings. No bridge and no mcdev dev options (use `up` for those).
# --pull copies config drift back into overrides/; --new (with --pull) also takes new files.
cmd_test() {
  local pull=0 new=0 a
  for a in "$@"; do
    case "$a" in
      --pull) pull=1 ;;
      --new) new=1 ;;
      *) die "usage: mcdev test [--pull] [--new]   (Riven packs only)" ;;
    esac
  done
  if [ "$BACKEND" != riven ]; then
    die "'mcdev test' is Riven's native test path and needs a Riven pack (riven.json). For this packwiz pack use 'mcdev up' (Prism <id>-dev) or 'mcdev up --via riven'."
  fi
  if [ "$new" = 1 ] && [ "$pull" = 0 ]; then
    die "'--new' only works together with '--pull' (riven test --pull --new)"
  fi
  need riven
  # `test` landed after the latest release; probe the binary instead of failing on a bare subcommand error.
  if ! (cd "$PACK_DIR" && riven test --help) >/dev/null 2>&1; then
    die "this riven ($(riven --version 2>/dev/null | awk '{print $2}')) has no 'test' command ('riven test --help' failed; the 1.3.2 release lacks it, master/next pre-release builds have it even when they print 1.3.2). Install a master/next build of riven, or use 'mcdev up' (Prism <id>-riven)."
  fi
  local args=(test)
  [ "$pull" = 1 ] && args+=(--pull)
  [ "$new" = 1 ] && args+=(--new)
  if [ "$pull" = 1 ]; then
    log "riven test --pull: copying config changes from Riven's test instance (_dev-$PACK) into overrides/"
  else
    log "riven test: Riven builds, installs into its test instance (_dev-$PACK) and launches with Riven's account/settings"
  fi
  (cd "$PACK_DIR" && riven "${args[@]}")
}

# Riven packs: `riven check` plus fresh client/server installs verified against riven.json.
cmd_check_riven() {
  local rc=0
  riven_check_native || rc=1
  mkdir -p "$CACHE_DIR/check"
  riven_export "$PACK_DIR"
  riven_install "$CACHE_DIR/check/client" client || rc=1
  python3 -I "$TOOL_DIR/verify_riven.py" "$PACK_DIR" "$CACHE_DIR/check/client" client || rc=1
  riven_install "$CACHE_DIR/check/server" server || rc=1
  python3 -I "$TOOL_DIR/verify_riven.py" "$PACK_DIR" "$CACHE_DIR/check/server" server || rc=1
  if [ "$rc" = 0 ]; then log "check PASSED"; else log "check FAILED"; fi
  return "$rc"
}

# Exercise the update loop on a scratch COPY of the pack (the repo is never modified):
# install, then remove a mod, add a mod, change a config and bump the version, and
# confirm the installer applies exactly that.
cmd_update_test() {
  if [ "$BACKEND" = riven ]; then cmd_update_test_riven; return; fi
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
  mkdir -p "$PACK_DIR/$(dirname "$cfg")"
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

# Riven packs: same round trip with Riven's own authoring commands on a scratch copy:
# baseline export+install, remove a mod, add a mod, add a config file, bump, reinstall.
cmd_update_test_riven() {
  need riven
  local work="$CACHE_DIR/update-test" pass=0 fail=0
  rm -rf "$work"; mkdir -p "$work"
  cp -rf "$PACK_DIR" "$work/pack"
  local pack="$work/pack" client="$work/client"
  mkdir -p "$client"
  check() { # check <description> <command...>
    local d="$1"; shift
    if "$@"; then pass=$((pass + 1)); log "  PASS  $d"; else fail=$((fail + 1)); printf '\033[1;31m[mcdev]   FAIL  %s\033[0m\n' "$d"; fi
  }
  rv() { (cd "$pack" && riven "$@"); }
  # One stable file path for both installs: Riven only removes stale files when the installed
  # source path is unchanged (it treats a different .riven path as a different pack).
  local file="$work/pack.riven"
  export_install() {
    log "riven export + install"
    (cd "$pack" && riven export riven --out "$file" --json) >"$work/export.json" 2>"$work/export.err" \
      || die "riven export failed; see $work/export.err"
    riven install "$file" --dir "$client" --side client --headless --json >"$work/install.json" 2>"$work/install.err" \
      || die "riven install failed; see $work/install.err"
  }

  export_install
  check "baseline verifies against riven.json" \
    python3 -I "$TOOL_DIR/verify_riven.py" "$pack" "$client" client

  local rm_id rm_path
  read -r rm_id rm_path < <(python3 -I - "$pack/riven.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
for e in p.get("content", []):
    if e.get("disabled") or e.get("group"):
        continue
    if e.get("side") in ("both", "client"):
        print(e["id"], e["file"]["path"])
        break
PY
)
  [ -n "$rm_id" ] || die "no removable client mod found in riven.json"

  log "mutating the scratch pack: remove '$rm_id', add a mod, edit a config, bump version"
  rv remove "$rm_id" --json >"$work/remove.json" 2>"$work/remove.err" \
    || die "riven remove failed for $rm_id; see $work/remove.err"
  local added_id="" cand
  for cand in dynamic-fps carry-on inventory-sorting; do
    if rv add "$cand" --side client --json >"$work/add.json" 2>"$work/add.err"; then added_id="$cand"; break; fi
  done
  [ -n "$added_id" ] || die "riven add failed for every candidate (see $work/add.err)"
  local cfg_rel="overrides/common/config/mcdev-update-test.toml"
  mkdir -p "$pack/$(dirname "$cfg_rel")"
  printf '# mcdev update test\nmarker = "%s"\n' "$$" > "$pack/$cfg_rel"
  rv bump 1.0.0-updatetest --json >"$work/bump.json" 2>"$work/bump.err" \
    || die "riven bump failed; see $work/bump.err"

  export_install
  check "removed mod file is gone ($rm_path)" test ! -e "$client/$rm_path"
  local added_path
  added_path="$(python3 -I - "$pack/riven.json" "$added_id" <<'PY'
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
hit = next((e for e in p.get("content", []) if e.get("id") == sys.argv[2]), None)
if hit is None:
    hit = next((e for e in p.get("content", []) if sys.argv[2] in e.get("id", "")), None)
print(hit["file"]["path"] if hit else "")
PY
)"
  check "a mod was added ($added_id)" test -n "$added_path"
  [ -n "$added_path" ] && check "added file is installed ($added_path)" test -e "$client/$added_path"
  check "new config file was installed" grep -q "marker = \"$$\"" "$client/config/mcdev-update-test.toml"
  check "installed state verifies against riven.json" \
    python3 -I "$TOOL_DIR/verify_riven.py" "$pack" "$client" client
  check "installed version is 1.0.0-updatetest" bash -c \
    'riven status --dir "$1" --json | python3 -I -c "import json,sys; sys.exit(0 if json.load(sys.stdin).get(\"version\") == \"1.0.0-updatetest\" else 1)"' _ "$client"
  log "update test: $pass passed, $fail failed (scratch copy kept in $work)"
  [ "$fail" = 0 ]
}

cmd_status() {
  local mods
  if [ "$BACKEND" = riven ]; then
    mods="$(python3 -I - "$PACK_DIR" <<'PY'
import json, sys
p = json.load(open(sys.argv[1] + "/riven.json", encoding="utf-8"))
print(sum(1 for e in p.get("content", []) if not e.get("disabled")))
PY
)"
  else
    mods="$(find "$PACK_DIR/mods" -name '*.pw.toml' 2>/dev/null | wc -l)"
  fi
  log "pack id:   $PACK ($PACK_DIR)"
  log "backend:   ${BACKEND:-unknown}$([ -n "$CONFIG_ROOT" ] && echo "   config root: $CONFIG_ROOT")"
  log "pack:      $(pack_get name) $(pack_get version)"
  log "minecraft: $(pack_get versions minecraft)   $(pack_loader): $(pack_get versions neoforge)"
  log "mods:      $mods in pack, $(find "$MC_DIR/mods" -maxdepth 1 -name '*.jar' 2>/dev/null | wc -l) installed"
  log "instance:  $INSTANCE_DIR $([ -d "$INSTANCE_DIR" ] && echo '(exists)' || echo '(not created yet)')"
  if [ "$BACKEND" = riven ] || [ "$VIA" = riven ]; then
    log "installer: riven ($(command -v riven >/dev/null && riven --version | awk '{print $2}' || echo 'not installed'))"
    if [ -d "$MC_DIR/.riven" ] && command -v riven >/dev/null; then
      riven status --dir "$MC_DIR" --json 2>/dev/null | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print("\033[1;34m[mcdev]\033[0m riven:     version %s, %s files, side %s, signed %s" % (d.get("version"), d.get("files"), d.get("side"), d.get("signed")))' || true
    fi
  else
    log "installer: packwiz-installer   url: $PACK_URL"
  fi
  if [ -f "$RIVEN_DATA/instances/$GUI_ID/instance.json" ]; then
    gui_state "$RIVEN_DATA/instances/$GUI_ID/minecraft"
    if [ "$GS_same_source" = 1 ]; then
      log "riven app: instance '$GUI_ID', pack $GS_version installed$([ "$GS_pending" = 1 ] && echo ', update ready (applies on next Play)')"
    fi
  fi
  log "account:   ${OFFLINE:+offline $OFFLINE}${OFFLINE:-${ACCOUNT:-(Prism default)}}   memory: ${MEM_MIN}-${MEM_MAX} MB"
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

# <work>/<pack>/ collects snapshot dirs from quest work (<name>_YYYYMMDD_HHMMSS, plan_v<N>).
# Keep the newest --keep N (default 2), delete the rest; --stage also drops stage/ (pack_graph.py rebuilds it).
cmd_clean_work() {
  local yes="" stage="" keep=2
  while [ $# -gt 0 ]; do
    case "$1" in
      -y) yes=1 ;; --stage) stage=1 ;;
      --keep) [ $# -ge 2 ] && [[ "$2" =~ ^[0-9]+$ ]] || die "--keep needs a number"; keep="$2"; shift ;;
      *) die "usage: mcdev clean-work [--keep N] [--stage] [-y]" ;;
    esac; shift
  done
  local work="$WORK_ROOT/$PACK"
  [ -d "$work" ] || { log "nothing to clean: $work does not exist"; return; }
  local victims
  victims="$(python3 -I - "$work" "$keep" "${stage:-}" <<'PY'
import re, sys
from pathlib import Path
work, keep, stage = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
snaps = [d for d in work.iterdir() if d.is_dir()
         and (re.fullmatch(r".+_\d{8}_\d{6}", d.name) or re.fullmatch(r"plan_v\d+", d.name))]
snaps.sort(key=lambda d: d.stat().st_mtime, reverse=True)
for d in snaps[keep:]:
    print(d)
if stage and (work / "stage").is_dir():
    print(work / "stage")
PY
)"
  [ -n "$victims" ] || { log "nothing to clean in $work"; return; }
  printf '%s\n' "$victims" | sed 's/^/  /'
  if [ -z "$yes" ]; then
    printf 'Delete these? [y/N] '; read -r ans; [ "$ans" = y ] || { log "cancelled"; return; }
  fi
  while IFS= read -r d; do
    case "$d" in "$work"/?*) rm -rf "$d" ;; *) die "refusing to delete outside $work: $d" ;; esac
  done <<< "$victims"
  log "cleaned $work"
}

# ---- Riven ----
# A Riven pack is exported (`.riven`) and installed by Riven. A packwiz pack can also be imported
# into a scratch Riven project under the cache (never keeping riven.json) and installed from an
# export, which keeps packwiz the source of truth.
RIVEN_DIR="$CACHE_DIR/riven"
RIVEN_FILE="$RIVEN_DIR/$PACK.riven"

riven_data_default() { # the Riven app's data folder (instances/, packs/), as Riven's data_dir() picks it
  case "$(uname -s)" in
    Darwin) echo "$HOME/Library/Application Support/Riven" ;;
    MINGW*|MSYS*|CYGWIN*) echo "${APPDATA:-$HOME/AppData/Roaming}/Riven" ;;
    *) echo "${XDG_DATA_HOME:-$HOME/.local/share}/riven" ;;
  esac
}
RIVEN_DATA="${MCDEV_RIVEN_DATA:-$(riven_data_default)}"
GUI_ID="${MCDEV_GUI_INSTANCE:-${PACK//_/-}}"   # the Riven app instance gui-add makes (ids are a-z0-9-)
GUI_FILE="$RIVEN_DATA/packs/mcdev-$PACK.riven" # fixed export it installs from (mcdev- keeps it apart from the app's own imports)

riven_import() { # packwiz only: import + check into $RIVEN_DIR/pack; returns 1 when check reports problems
  need riven
  local proj="$RIVEN_DIR/pack" rc=0
  rm -rf "$proj"; mkdir -p "$proj"
  log "riven $(riven --version 2>/dev/null | awk '{print $2}'): importing $PACK_DIR"
  (cd "$proj" && riven import packwiz "$PACK_DIR" --json) >"$RIVEN_DIR/import.json" 2>"$RIVEN_DIR/import.err" \
    || { python3 -I "$TOOL_DIR/riven_report.py" import "$RIVEN_DIR/import.json" || true; die "riven import failed; see $RIVEN_DIR/import.err"; }
  python3 -I "$TOOL_DIR/riven_report.py" import "$RIVEN_DIR/import.json" || true
  log "riven: checking (downloads jars into Riven's store the first time)"
  (cd "$proj" && riven check --json) >"$RIVEN_DIR/check.json" 2>"$RIVEN_DIR/check.err" || true
  python3 -I "$TOOL_DIR/riven_report.py" check "$RIVEN_DIR/check.json" || rc=1
  return "$rc"
}

riven_check_native() { # Riven pack: `riven check` in the pack; returns 1 on issues/problems
  need riven
  mkdir -p "$RIVEN_DIR"
  log "riven $(riven --version 2>/dev/null | awk '{print $2}'): checking $PACK_DIR"
  (cd "$PACK_DIR" && riven check --json) >"$RIVEN_DIR/check.json" 2>"$RIVEN_DIR/check.err" || true
  python3 -I "$TOOL_DIR/riven_report.py" check "$RIVEN_DIR/check.json"
}

riven_export() { # [project dir] [out file] (defaults: the scratch import of a packwiz pack; $RIVEN_FILE)
  local proj="${1:-$RIVEN_DIR/pack}" out="${2:-$RIVEN_FILE}"
  mkdir -p "$RIVEN_DIR"
  rm -f "$out"
  (cd "$proj" && riven export riven --out "$out" --json) >"$RIVEN_DIR/export.json" 2>"$RIVEN_DIR/export.err" \
    || die "riven export failed; see $RIVEN_DIR/export.err"
  python3 -I "$TOOL_DIR/riven_report.py" export "$RIVEN_DIR/export.json" || die "riven export failed"
}

riven_install() { # riven_install <game dir> <side>
  local dir="$1" side="$2"
  mkdir -p "$dir"
  riven install "$RIVEN_FILE" --dir "$dir" --side "$side" --headless --json >"$RIVEN_DIR/install.json" 2>"$RIVEN_DIR/install.err" \
    || { python3 -I "$TOOL_DIR/riven_report.py" install "$RIVEN_DIR/install.json" || true; die "riven install failed; see $RIVEN_DIR/install.err"; }
  python3 -I "$TOOL_DIR/riven_report.py" install "$RIVEN_DIR/install.json" || die "riven install failed"
}

riven_sync() { # packwiz + --via riven: import, build the .riven file, install into the <id>-riven instance
  mkdir -p "$RIVEN_DIR"
  riven_import || warn "riven check reported problems (above); installing anyway"
  riven_export
  ensure_instance
  riven_install "$MC_DIR" client
}

riven_pack_sync() { # up/sync for a Riven pack: export the project and install into <id>-riven
  need riven
  mkdir -p "$RIVEN_DIR"
  riven_export "$PACK_DIR"
  ensure_instance
  riven_install "$MC_DIR" client
}

cmd_riven_check() {
  if [ "$BACKEND" = riven ]; then
    if riven_check_native; then log "riven-check PASSED"; else log "riven-check FAILED"; return 1; fi
  else
    mkdir -p "$RIVEN_DIR"
    refresh_pack
    if riven_import; then log "riven-check PASSED"; else log "riven-check FAILED"; return 1; fi
  fi
}

# riven-install --dir <game dir> [--side client|server] [-y]
cmd_riven_install() {
  local dir="" side=client yes=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --dir) dir="${2:?--dir needs a folder}"; shift 2 ;;
      --dir=*) dir="${1#*=}"; shift ;;
      --side) side="${2:?--side needs client or server}"; shift 2 ;;
      -y|--yes) yes=1; shift ;;
      *) die "usage: mcdev riven-install --dir <game dir> [--side client|server] [-y]" ;;
    esac
  done
  [ -n "$dir" ] || die "usage: mcdev riven-install --dir <game dir> [--side client|server] [-y]"
  case "$side" in client|server) ;; *) die "--side must be client or server" ;; esac
  mkdir -p "$dir"; dir="$(cd "$dir" && pwd)"
  case "$dir/" in
    "$PRISM_DATA/instances/$DEV_INSTANCE_ID/"*) die "refusing: $dir belongs to the packwiz-managed instance '$DEV_INSTANCE_ID'; use another folder or 'mcdev up'" ;;
    "$PRISM_DATA/instances/$INSTANCE_ID/"*) die "refusing: $dir belongs to mcdev's '$INSTANCE_ID' instance; use 'mcdev up'/'sync' for it" ;;
    "$PACK_DIR/"*|"$ROOT/") die "refusing to install into the pack or project folder: $dir" ;;
  esac
  if [ -z "$yes" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ] && [ ! -d "$dir/.riven" ]; then
    die "$dir is not empty and was not installed by Riven; pass -y to install there anyway (Riven replaces only its own files; worlds stay)"
  fi
  mkdir -p "$RIVEN_DIR"
  if [ "$BACKEND" = riven ]; then
    riven_export "$PACK_DIR"
  else
    refresh_pack
    riven_import || warn "riven check reported problems (above); installing anyway"
    riven_export
  fi
  riven_install "$dir" "$side"
  if [ "$side" = server ]; then
    log "Riven installs mods and files, not the loader: install NeoForge $(pack_get versions neoforge) for Minecraft $(pack_get versions minecraft) in $dir yourself"
  else
    log "installed into $dir. To play it, open that folder's instance in your launcher (or the Riven app)"
  fi
}

# ---- Riven app instance (gui-add / gui-update) ----
# A lasting instance of the pack in the Riven app, next to Riven's own test instance _dev-<id>.
# The pack is exported to one fixed file ($GUI_FILE) and the instance installs from that path, so
# Riven treats every re-export as an update of the same pack: pressing Play applies it first
# (stale files removed, worlds kept). Riven compares the file's sha256 with the installed etag;
# `riven status` cannot report it (it only checks http sources), so riven_gui.py state does.
# No bridge, no dev options, no release: mcdev never runs riven build/publish/deploy/gc here.

gui_check_id() {
  [[ "$GUI_ID" =~ ^[a-z0-9][a-z0-9-]*$ ]] \
    || die "invalid Riven instance id '$GUI_ID' (lowercase letters, digits and -; '_dev-*' belongs to riven test)"
}

gui_export() { # export the pack to $GUI_FILE; sets GUI_EXPORT=changed|same
  local tmp="$RIVEN_DATA/packs/.mcdev-$PACK.partial.riven"
  mkdir -p "$RIVEN_DATA/packs" "$RIVEN_DIR"
  if [ "$BACKEND" = riven ]; then
    riven_export "$PACK_DIR" "$tmp"
  else
    refresh_pack
    riven_import || warn "riven check reported problems (above); exporting anyway"
    riven_export "$RIVEN_DIR/pack" "$tmp"
  fi
  if [ -f "$GUI_FILE" ] && cmp -s "$tmp" "$GUI_FILE"; then
    rm -f "$tmp"; GUI_EXPORT=same
  else
    mv -f "$tmp" "$GUI_FILE"; GUI_EXPORT=changed
  fi
}

gui_state() { # <game dir>: sets GS_installed GS_source GS_same_source GS_version GS_files GS_etag GS_file_sha GS_pending
  local k v
  while IFS='=' read -r k v; do printf -v "GS_$k" '%s' "$v"; done \
    < <(python3 -I "$TOOL_DIR/riven_gui.py" state "$1" "$GUI_FILE")
}

gui_sync_instance() { # <instance.json> [--own-mods]: create it, or align minecraft/loader with the pack
  local f="$1"; shift
  python3 -I "$TOOL_DIR/riven_gui.py" instance "$f" --name "$GUI_NAME" \
    --mc "$(pack_get versions minecraft)" --loader-type "$(pack_loader)" \
    --loader-version "$(pack_get versions neoforge)" "$@"
}

# gui-add [--instance <id>] [--name <name>] [--groups <groups>] [--own-mods]
cmd_gui_add() {
  local groups="" own=() usage="usage: mcdev gui-add [--instance <id>] [--name <name>] [--groups <groups>] [--own-mods]"
  GUI_NAME=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --instance) GUI_ID="${2:?--instance needs an id}"; shift 2 ;;
      --instance=*) GUI_ID="${1#*=}"; shift ;;
      --name) GUI_NAME="${2:?--name needs a value}"; shift 2 ;;
      --name=*) GUI_NAME="${1#*=}"; shift ;;
      --groups) groups="${2:?--groups needs a list}"; shift 2 ;;
      --groups=*) groups="${1#*=}"; shift ;;
      --own-mods) own=(--own-mods); shift ;;
      *) die "$usage" ;;
    esac
  done
  gui_check_id
  need riven
  local inst="$RIVEN_DATA/instances/$GUI_ID"
  if [ -e "$inst" ]; then
    [ -f "$inst/instance.json" ] || die "$inst exists but is not a Riven instance; choose another id with --instance <id>"
    gui_state "$inst/minecraft"
    [ "$GS_same_source" = 1 ] && die "Riven instance '$GUI_ID' already follows this pack; use 'mcdev gui-update'"
    die "Riven instance '$GUI_ID' already exists (installed from ${GS_source:-no pack}); choose another id with --instance <id>"
  fi
  [ -n "$GUI_NAME" ] || GUI_NAME="$(pack_get name)"
  [ -n "$GUI_NAME" ] || GUI_NAME="$PACK"

  log "exporting $PACK to $GUI_FILE"
  gui_export
  # Built beside instances/ and moved in at the end, so the app never lists a half-installed
  # instance. Same filesystem: Riven hardlinks installed files from its store.
  local tmp
  tmp="$(mktemp -d "$RIVEN_DATA/.mcdev-new-XXXXXX")"
  mkdir -p "$tmp/minecraft"
  local args=(install "$GUI_FILE" --dir "$tmp/minecraft" --side client --headless --json)
  [ -z "$groups" ] || args+=(--groups "$groups")
  log "installing into a new Riven instance '$GUI_ID'"
  if ! riven "${args[@]}" >"$RIVEN_DIR/install.json" 2>"$RIVEN_DIR/install.err"; then
    python3 -I "$TOOL_DIR/riven_report.py" install "$RIVEN_DIR/install.json" || true
    rm -rf "$tmp"; die "riven install failed; see $RIVEN_DIR/install.err"
  fi
  python3 -I "$TOOL_DIR/riven_report.py" install "$RIVEN_DIR/install.json" || { rm -rf "$tmp"; die "riven install failed"; }
  gui_sync_instance "$tmp/instance.json" "${own[@]+"${own[@]}"}" >/dev/null || { rm -rf "$tmp"; die "could not write $tmp/instance.json"; }
  mkdir -p "$RIVEN_DATA/instances"
  [ ! -e "$inst" ] || { rm -rf "$tmp"; die "$inst appeared while installing; nothing changed"; }
  mv -f "$tmp" "$inst"
  log "created Riven instance '$GUI_ID' (\"$GUI_NAME\") at $inst"
  log "open the Riven app and press Play (restart the app if the instance is not listed)"
  log "after pack changes: mcdev gui-update; Riven applies the update the next time you press Play"
}

# gui-update [--instance <id>] [--now]
cmd_gui_update() {
  local now=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --instance) GUI_ID="${2:?--instance needs an id}"; shift 2 ;;
      --instance=*) GUI_ID="${1#*=}"; shift ;;
      --now) now=1; shift ;;
      *) die "usage: mcdev gui-update [--instance <id>] [--now]" ;;
    esac
  done
  gui_check_id
  need riven
  local inst="$RIVEN_DATA/instances/$GUI_ID"
  [ -f "$inst/instance.json" ] || die "no Riven instance '$GUI_ID' ($inst); create it with 'mcdev gui-add'"
  gui_state "$inst/minecraft"
  [ "$GS_installed" = 1 ] || die "Riven instance '$GUI_ID' has no pack installed; mcdev only updates instances made by 'mcdev gui-add'"
  [ "$GS_same_source" = 1 ] \
    || die "Riven instance '$GUI_ID' installs from $GS_source, not $GUI_FILE; mcdev only updates instances made by 'mcdev gui-add'"

  log "exporting $PACK to $GUI_FILE"
  gui_export
  gui_state "$inst/minecraft"
  if [ "$GS_pending" != 1 ]; then
    log "Riven instance '$GUI_ID' is up to date (pack $(pack_get version), $GS_files files)"
    return 0
  fi
  if [ "$now" = 0 ]; then
    log "update ready for '$GUI_ID' (installed $GS_version, pack $(pack_get version)): Riven applies it the next time you press Play"
    log "to apply it now instead: mcdev gui-update --now"
    return 0
  fi
  local pid
  if pid="$(python3 -I "$TOOL_DIR/riven_gui.py" running "$inst")"; then
    die "the game is running in Riven instance '$GUI_ID' (pid $pid); close it, or let Riven apply the update on the next Play"
  fi
  log "installing the update into '$GUI_ID'"
  riven install --dir "$inst/minecraft" --side client --headless --json >"$RIVEN_DIR/install.json" 2>"$RIVEN_DIR/install.err" \
    || { python3 -I "$TOOL_DIR/riven_report.py" install "$RIVEN_DIR/install.json" || true; die "riven install failed; see $RIVEN_DIR/install.err"; }
  python3 -I "$TOOL_DIR/riven_report.py" install "$RIVEN_DIR/install.json" || die "riven install failed"
  # A CLI install does not touch instance.json; Riven's own pre-Play update aligns these too.
  GUI_NAME="$PACK"
  local synced
  synced="$(gui_sync_instance "$inst/instance.json")" || die "could not update $inst/instance.json"
  [ "$synced" != synced ] \
    || log "instance.json: Minecraft/loader set to the pack's ($(pack_get versions minecraft), $(pack_loader) $(pack_get versions neoforge))"
  log "updated Riven instance '$GUI_ID'"
}

require_pack() {
  [ -n "$PACK" ] && [ -n "$BACKEND" ] && return 0
  if [ -z "$PACK" ]; then
    printf '\033[1;31m[mcdev] more than one pack (or none) in packs/: choose one with --pack <id> or MCDEV_PACK.\033[0m\n' >&2
  else
    printf '\033[1;31m[mcdev] no pack "%s": %s has no pack.toml or riven.json.\033[0m\n' "$PACK" "$PACK_DIR" >&2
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
  local dirs=() d
  if [ -n "$SINGLE_PACK" ]; then
    dirs=("$ROOT")
  else
    for d in "$ROOT"/packs/*/; do
      [ -f "$d/pack.toml" ] || [ -f "$d/riven.json" ] || continue
      dirs+=("${d%/}")
    done
  fi
  python3 -I - "$PACK" "${dirs[@]+"${dirs[@]}"}" <<'PY'
import json, sys, tomllib
from pathlib import Path

selected, dirs = sys.argv[1], sys.argv[2:]
print("%-14s %-8s %-22s %-8s %-8s %-10s %5s  %s" % (
    "PACK", "BACKEND", "NAME", "VERSION", "MC", "LOADER", "MODS", "INSTANCE"))
for raw in dirs:
    d = Path(raw)
    bid = d.name + ("*" if d.name == selected else "")
    if (d / "riven.json").is_file():
        p = json.load(open(d / "riven.json", encoding="utf-8"))
        load = p.get("loader") or {}
        mods = sum(1 for e in p.get("content", []) if not e.get("disabled"))
        print("%-14s %-8s %-22s %-8s %-8s %-10s %5d  %s" % (
            bid, "riven", str(p.get("name", "?"))[:22], p.get("version", "?"),
            p.get("minecraft", "?"), load.get("type", "?"), mods, d.name + "-riven"))
        continue
    if (d / "pack.toml").is_file():
        try:
            p = tomllib.load(open(d / "pack.toml", "rb"))
        except Exception:
            print("%-14s %s" % (bid, "invalid pack.toml"))
            continue
        v = p.get("versions", {})
        loader = next((l for l in ("neoforge", "forge", "fabric", "quilt") if l in v), "?")
        mods = len(list((d / "mods").glob("*.pw.toml")))
        print("%-14s %-8s %-22s %-8s %-8s %-10s %5d  %s" % (
            bid, "packwiz", str(p.get("name", "?"))[:22], p.get("version", "?"),
            v.get("minecraft", "?"), loader, mods, d.name + "-dev"))
        continue
    print("%-14s %s" % (bid, "no pack.toml or riven.json"))
print("(* = selected pack; choose another with: mcdev --pack <id> <command>)")
PY
}

# Create packs/<id>/ with the chosen backend. Minecraft and NeoForge default to those of
# --from <id>, or of the selected/only pack. Without --format the backend is asked for (and is
# required when not interactive: no silent default).
cmd_new_pack() {
  local id="${1:-}" name="" mc="" nf="" from="$PACK" format=""
  [ -n "$id" ] || die "usage: mcdev new-pack <id> [--format packwiz|riven] [--name N] [--mc V] [--neoforge V] [--from <id>]"
  [ -z "$SINGLE_PACK" ] || die "new-pack needs the packs/<id>/ layout; $ROOT is a single pack"
  [[ "$id" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid pack id '$id' (lowercase letters, digits, - and _)"
  shift
  while [ $# -gt 0 ]; do
    case "$1" in
      --format) format="${2:?--format needs packwiz or riven}"; shift 2 ;;
      --format=*) format="${1#*=}"; shift ;;
      --name) name="${2:?--name needs a value}"; shift 2 ;;
      --mc) mc="${2:?--mc needs a value}"; shift 2 ;;
      --neoforge) nf="${2:?--neoforge needs a value}"; shift 2 ;;
      --from) from="${2:?--from needs a pack id}"; shift 2 ;;
      *) die "unknown option: $1" ;;
    esac
  done
  if [ -z "$format" ]; then
    if [ -t 0 ] && [ -t 1 ]; then
      printf 'Backend for packs/%s: [packwiz/riven] ' "$id"
      read -r format
    else
      die "choose the backend with --format packwiz|riven (there is no default)"
    fi
  fi
  case "$format" in packwiz|riven) ;; *) die "--format must be packwiz or riven, not '$format'" ;; esac

  local dest="$ROOT/packs/$id"
  [ ! -e "$dest" ] || die "$dest already exists"
  if [ -n "$from" ] && [ -z "$(detect_backend "$ROOT/packs/$from")" ]; then
    die "--from '$from' is not a pack (no pack.toml or riven.json)"
  fi
  if [ -z "$mc" ] && [ -n "$from" ]; then mc="$(pack_meta_of "$ROOT/packs/$from" minecraft)"; fi
  if [ -z "$nf" ] && [ -n "$from" ]; then nf="$(pack_meta_of "$ROOT/packs/$from" loader_version)"; fi
  [ -n "$mc" ] && [ -n "$nf" ] || die "give --mc and --neoforge (or --from <id> to copy them from a pack)"

  mkdir -p "$dest"
  if [ "$format" = riven ]; then
    need riven
    [ -z "$name" ] || warn "Riven takes the pack name from the folder; '$name' is not applied (rename it in the launcher)"
    mkdir -p "$CACHE_DIR"
    if ! (cd "$dest" && riven init --mc "$mc" --loader "neoforge@$nf" --json) >"$CACHE_DIR/new-pack.json" 2>"$CACHE_DIR/new-pack.err"; then
      rm -rf "$dest"; die "riven init failed; see $CACHE_DIR/new-pack.err"
    fi
    printf 'dist/\nexports/\n.riven/\n' > "$dest/.gitignore"
    log "created $dest (Riven, Minecraft $mc, NeoForge $nf)"
    log "next: cd packs/$id && riven add <mod>;  then: mcdev --pack $id up"
    return 0
  fi

  (cd "$dest" && "$(find_packwiz)" init --name "${name:-$id}" --version 1.0.0 \
      --mc-version "$mc" --modloader neoforge --neoforge-version "$nf" -y >/dev/null) \
    || { rm -rf "$dest"; die "packwiz init failed"; }
  # Exports land in the pack root; ignore only those, never resource-pack or datapack zips in subfolders.
  printf '# Exported archives (packwiz curseforge/modrinth export)\n/*.zip\n*.mrpack\n' > "$dest/.gitignore"
  (cd "$dest" && "$(find_packwiz)" refresh >/dev/null)
  log "created $dest (packwiz, Minecraft $mc, NeoForge $nf)"
  log "next: cd packs/$id && packwiz modrinth add <mod>;  then: mcdev --pack $id up"
}

main() {
  need curl; need python3; need ss
  local cmd="${1:-}"; shift || true
  case "$cmd" in
    packs)  cmd_packs ;;
    new-pack) cmd_new_pack "$@" ;;
    up)     require_pack; require_via_ok; bridge_busy_check
            if [ "$BACKEND" = riven ]; then riven_pack_sync
            elif [ "$VIA" = riven ]; then riven_sync
            else refresh_pack; ensure_instance; start_server; run_installer; fi
            ensure_bridge; ensure_jei_export; apply_options; launch_game ;;
    sync)   require_pack; require_via_ok
            if [ "$BACKEND" = riven ]; then riven_pack_sync
            elif [ "$VIA" = riven ]; then riven_sync
            else refresh_pack; ensure_instance; start_server; run_installer; fi
            ensure_bridge; ensure_jei_export; apply_options ;;
    test)   require_pack; cmd_test "$@" ;;
    riven-check) require_pack; cmd_riven_check ;;
    riven-install) require_pack; [ "$VIA" = packwiz ] || die "riven-install takes --dir, not --via"; cmd_riven_install "$@" ;;
    gui-add)    require_pack; require_no_via_riven gui-add; cmd_gui_add "$@" ;;
    gui-update) require_pack; require_no_via_riven gui-update; cmd_gui_update "$@" ;;
    check)  require_pack; require_no_via_riven check; cmd_check ;;
    update-test) require_pack; require_no_via_riven update-test; cmd_update_test ;;
    logs)   cmd_logs "$@" ;;
    report) require_pack; cmd_report "$@" ;;
    export-recipes) require_pack; require_no_via_riven export-recipes; cmd_export_recipes "$@" ;;
    status) require_pack; cmd_status ;;
    reset)  cmd_reset "$@" ;;
    clean-work) require_pack; cmd_clean_work "$@" ;;
    *)      awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "${BASH_SOURCE[0]}"; [ -z "$cmd" ] || exit 2 ;;
  esac
}

main "$@"
