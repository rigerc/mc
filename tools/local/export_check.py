#!/usr/bin/env python3
"""Is a JEI export (quests/.work/<pack>/jei_export/) still valid for the dev instance's mods?

usage: export_check.py <export_dir> <mods_dir>

Compares meta.json's "jar_signature" with the one computed from <mods_dir>: sha256 of the
sorted "filename:size" lines of the top-level *.jar files, ignoring dev tooling (mcmcp*,
spark*, questgen-export*). This mirrors ExportJob.jarSignature in tools/local/jei-export.

Prints fresh / stale / missing. Exit code: 0 fresh, 1 stale, 3 missing.
"""
import hashlib
import json
import sys
from pathlib import Path

IGNORED = ("mcmcp", "spark", "questgen-export")


def jar_signature(mods: Path) -> tuple[str, dict[str, int]]:
    entries = {}
    for p in mods.glob("*.jar"):
        if p.is_file() and not p.name.lower().startswith(IGNORED):
            entries[p.name] = p.stat().st_size
    text = "\n".join(sorted(f"{n}:{s}" for n, s in entries.items()))
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), entries


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    export, mods = Path(sys.argv[1]), Path(sys.argv[2])
    meta_file = export / "meta.json"
    if not meta_file.is_file() or not (export / "done").exists():
        print(f"missing: no completed export in {export}")
        return 3
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if not mods.is_dir():
        print(f"stale: the dev instance has no mods folder yet ({mods}); run 'mcdev sync'")
        return 1
    sig, entries = jar_signature(mods)
    if meta.get("jar_signature") == sig:
        c = meta.get("counts", {})
        print(f"fresh: export of {meta.get('finished', '?')} matches the instance "
              f"({c.get('categories', '?')} categories, {c.get('recipes', '?')} recipes)")
        return 0
    old = {m["id"]: m["version"] for m in meta.get("mods", [])}
    print(f"stale: the instance's mod jars changed since the export of {meta.get('finished', '?')} "
          f"({len(old)} mods then, {len(entries)} jars now). Re-run: mcdev export-recipes")
    return 1


if __name__ == "__main__":
    sys.exit(main())
