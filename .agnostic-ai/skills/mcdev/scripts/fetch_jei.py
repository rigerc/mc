#!/usr/bin/env python3
"""Install JEI into a game directory when the pack does not ship it (needed by the recipe exporter).

usage: fetch_jei.py <minecraft_version> <loader> <mods_dir> <cache_dir>

Looks up the newest JEI build for the Minecraft version and loader on Modrinth, verifies the
download against Modrinth's SHA-512, and copies it into <mods_dir>. Prints the file name.
Does nothing (prints the existing name) if a JEI jar is already in <mods_dir>.

The chosen build is pinned in <cache_dir>/jei-<mc>-<loader>.json (version number, file name,
sha512); later runs reuse that build and skip the API. Delete the file to pick up a newer one.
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


def sha512(path: Path) -> str:
    return hashlib.sha512(path.read_bytes()).hexdigest()


def main() -> int:
    if len(sys.argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    mc, loader, mods, cache = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    existing = sorted(p for p in mods.glob("*.jar") if p.name.lower().startswith("jei-"))
    if existing:
        print(existing[0].name)
        return 0
    cache.mkdir(parents=True, exist_ok=True)
    pin = cache / f"jei-{mc}-{loader}.json"
    rec = None
    if pin.exists():
        rec = json.loads(pin.read_text(encoding="utf-8"))
        if not (cache / rec["filename"]).exists():
            rec = None
    if rec is None:
        q = urllib.parse.urlencode({"game_versions": json.dumps([mc]), "loaders": json.dumps([loader])})
        try:
            versions = json.loads(get(f"https://api.modrinth.com/v2/project/jei/version?{q}"))
        except Exception as e:  # noqa: BLE001
            print(f"could not query Modrinth for JEI: {e}", file=sys.stderr)
            return 1
        if not versions:
            print(f"no JEI build for {loader} {mc} on Modrinth", file=sys.stderr)
            return 1
        files = versions[0]["files"]
        f = next((x for x in files if x.get("primary")), files[0])
        rec = {"version": versions[0]["version_number"], "filename": f["filename"],
               "url": f["url"], "sha512": f["hashes"]["sha512"]}
    path = cache / rec["filename"]
    if not (path.exists() and sha512(path) == rec["sha512"]):
        path.write_bytes(get(rec["url"]))
        if sha512(path) != rec["sha512"]:
            path.unlink()
            print(f"checksum mismatch for {rec['filename']}; deleted", file=sys.stderr)
            return 1
    pin.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    mods.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, mods / rec["filename"])
    print(rec["filename"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
