#!/usr/bin/env bash
# Build the HTML report for one pack. Local only: HTML is never generated in CI
# (tools/reports/publish.sh calls this for each pack and puts the result on gh-pages).
#
#   tools/reports/pack-report.sh <pack dir> <out dir> <cache dir>
#
# Installs the pack's client side with packwiz-installer into <cache dir>/install (incremental:
# keep that folder between runs), fetches the vanilla client jar (SHA-1 checked against Mojang's
# manifest; Prism's copy is reused when it has one), then runs the mcdev skill's pack_report_builder.py with both as icon sources.
# Writes <out dir>/index.html and <out dir>/report.json (metadata for the site index).
# Mods whose authors block third-party downloads are skipped (no icons), never fetched another way.
set -euo pipefail

[ $# -eq 3 ] || { echo "usage: $0 <pack dir> <out dir> <cache dir>" >&2; exit 2; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PACK="$(cd "$1" && pwd)"; OUT="$2"; CACHE="$3"
BUILDER="$ROOT/.agnostic-ai/skills/mcdev/scripts/pack_report_builder.py"
BOOT_URL="https://github.com/packwiz/packwiz-installer-bootstrap/releases/latest/download/packwiz-installer-bootstrap.jar"
PORT="${PACK_REPORT_PORT:-8765}"
mkdir -p "$OUT" "$CACHE/install"
OUT="$(cd "$OUT" && pwd)"; CACHE="$(cd "$CACHE" && pwd)"
note() { printf '[pack-report] %s\n' "$*"; }
warn() { printf '[pack-report] warning: %s\n' "$*" >&2; }

toml() { python3 -I -c 'import sys, tomllib; d = tomllib.load(open(sys.argv[1], "rb"))
for k in sys.argv[2:]: d = d.get(k, "") if isinstance(d, dict) else ""
print(d)' "$PACK/pack.toml" "$@"; }
MC="$(toml versions minecraft)"
ID="$(basename "$PACK")"
note "$ID: $(toml name) $(toml version), Minecraft $MC"

# 1. client mods (for item icons and names), installed from a scratch copy of the pack so the
#    index can be refreshed there and mods that need a manual download can be dropped: one such
#    mod makes packwiz-installer cancel the whole update.
command -v packwiz >/dev/null || { echo "packwiz is required" >&2; exit 1; }
SRC="$CACHE/pack-src"
rm -rf "$SRC"; cp -rf "$PACK" "$SRC"
(cd "$SRC" && packwiz refresh >/dev/null)
BOOT="$CACHE/packwiz-installer-bootstrap.jar"
[ -s "$BOOT" ] || curl -fsSL "$BOOT_URL" -o "$BOOT"
python3 -I -m http.server "$PORT" --bind 127.0.0.1 --directory "$SRC" >"$CACHE/http.log" 2>&1 &
SRV=$!
trap 'kill "$SRV" 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do curl -fs "http://127.0.0.1:$PORT/pack.toml" -o /dev/null && break; sleep 0.2; done
skipped=""
for pass in 1 2; do
  note "installing client mods, pass $pass (packwiz-installer; incremental in $CACHE/install)"
  set +e
  (cd "$CACHE/install" && java -jar "$BOOT" -g -s client "http://127.0.0.1:$PORT/pack.toml") >"$CACHE/install.log" 2>&1
  rc=$?
  set -e
  manual="$(grep -oE 'save this file to .+$' "$CACHE/install.log" | sed 's/^save this file to //' | xargs -r -n1 basename | sort -u || true)"
  [ -n "$manual" ] && [ "$pass" = 1 ] || break
  for name in $manual; do   # drop the blocked mods from the scratch copy and retry
    grep -lF "filename = \"$name\"" "$SRC"/mods/*.pw.toml 2>/dev/null | xargs -r rm -f
    skipped="$skipped $name"
  done
  (cd "$SRC" && packwiz refresh >/dev/null)
done
kill "$SRV" 2>/dev/null || true
if [ -n "$skipped" ]; then
  warn "$ID: skipped$skipped (the author blocks third-party downloads; no icons from it)"
fi
if [ "$rc" != 0 ]; then
  warn "$ID: packwiz-installer exited with $rc; building the report with what was installed"
  tail -20 "$CACHE/install.log" >&2
fi
note "$(find "$CACHE/install/mods" -maxdepth 1 -name '*.jar' 2>/dev/null | wc -l) mod jars installed"

# 2. vanilla client jar
VANILLA="$CACHE/minecraft-$MC-client.jar"
PRISM_JAR="${PRISM_DATA:-$HOME/.local/share/PrismLauncher}/libraries/com/mojang/minecraft/$MC/minecraft-$MC-client.jar"
if [ ! -s "$VANILLA" ] && [ -s "$PRISM_JAR" ]; then
  VANILLA="$PRISM_JAR"
elif [ ! -s "$VANILLA" ]; then
  note "downloading the vanilla $MC client jar"
  python3 -I - "$MC" "$VANILLA" <<'PY'
import hashlib, json, sys, urllib.request
mc, dest = sys.argv[1], sys.argv[2]
def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "pack-report"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()
manifest = json.loads(get("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"))
entry = next(v for v in manifest["versions"] if v["id"] == mc)
client = json.loads(get(entry["url"]))["downloads"]["client"]
data = get(client["url"])
if hashlib.sha1(data).hexdigest() != client["sha1"]:
    sys.exit("vanilla client jar: SHA-1 mismatch")
open(dest, "wb").write(data)
PY
fi

# 3. report
python3 -B -I "$BUILDER" "$PACK" -o "$OUT/index.html" --mods-dir "$CACHE/install/mods" --vanilla-jar "$VANILLA" \
  | tee "$CACHE/report.log"
python3 -I - "$PACK" "$OUT/report.json" "$CACHE/report.log" <<'PY'
import datetime, json, os, re, subprocess, sys, tomllib
pack, dest, log = sys.argv[1:4]
d = tomllib.load(open(os.path.join(pack, "pack.toml"), "rb"))
v = d.get("versions", {})
loader = next((k for k in ("neoforge", "forge", "fabric", "quilt") if k in v), "")
icons = re.search(r"Icons: (\d+)/(\d+)", open(log).read())
git = lambda *a: subprocess.run(["git", "-C", pack, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
commit = git("rev-parse", "HEAD")[:12]
dirty = bool(commit and git("status", "--porcelain", "--", "."))
json.dump({
    "id": os.path.basename(os.path.abspath(pack)), "name": d.get("name", ""), "version": d.get("version", ""),
    "author": d.get("author", ""), "minecraft": v.get("minecraft", ""), "loader": loader,
    "loader_version": v.get(loader, ""),
    "mods": len([f for f in os.listdir(os.path.join(pack, "mods")) if f.endswith(".pw.toml")]),
    "icons": f"{icons.group(1)}/{icons.group(2)}" if icons else "",
    "commit": commit, "dirty": dirty, "built": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
}, open(dest, "w"), indent=2)
PY
note "wrote $OUT/index.html"
