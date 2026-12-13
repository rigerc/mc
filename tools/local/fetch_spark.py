#!/usr/bin/env python3
"""Install the spark profiler into a game directory when the pack does not ship it.

usage: fetch_spark.py <minecraft_version> <loader> <mods_dir> <cache_dir>

Looks up the newest spark build for the Minecraft version and loader on Modrinth, verifies
the download against Modrinth's SHA-512, and copies it into <mods_dir>. Prints the file name.
Does nothing (prints the existing name) if a spark jar is already in <mods_dir>.
"""
import hashlib
import json
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "modpack-dev-tooling/1.0"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def main() -> int:
    if len(sys.argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    mc, loader, mods, cache = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    existing = sorted(mods.glob("spark*.jar"))
    if existing:
        print(existing[0].name)
        return 0
    q = urllib.parse.urlencode({"game_versions": json.dumps([mc]), "loaders": json.dumps([loader])})
    try:
        versions = json.loads(get(f"https://api.modrinth.com/v2/project/spark/version?{q}"))
    except Exception as e:  # noqa: BLE001
        print(f"could not query Modrinth for spark: {e}", file=sys.stderr)
        return 1
    if not versions:
        print(f"no spark build for {loader} {mc} on Modrinth", file=sys.stderr)
        return 1
    files = versions[0]["files"]
    f = next((x for x in files if x.get("primary")), files[0])
    want = f["hashes"]["sha512"]
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f["filename"]
    if not (path.exists() and hashlib.sha512(path.read_bytes()).hexdigest() == want):
        path.write_bytes(get(f["url"]))
        if hashlib.sha512(path.read_bytes()).hexdigest() != want:
            path.unlink()
            print(f"checksum mismatch for {f['filename']}; deleted", file=sys.stderr)
            return 1
    mods.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, mods / f["filename"])
    print(f["filename"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
