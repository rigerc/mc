#!/usr/bin/env python3
"""Verify an installed game/server directory against a packwiz pack.

usage: verify.py <pack_dir> <install_dir> <client|server>

Checks, for every entry in index.toml:
  * the file the installer should have written exists
  * its hash matches (metafiles: the hash in the .pw.toml; plain files: the index hash)
  * files for the other side (e.g. a client-only mod in a server install) are absent
Reports leftovers in mods/ that the pack does not know about. Exit code 1 on any failure.
"""
import hashlib
import sys
import tomllib
from pathlib import Path


def digest(path: Path, fmt: str):
    if fmt not in hashlib.algorithms_available:
        return None
    h = hashlib.new(fmt)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[3] not in ("client", "server"):
        print(__doc__)
        return 2
    pack, inst, side = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    other = "server" if side == "client" else "client"
    index = tomllib.loads((pack / "index.toml").read_text(encoding="utf-8"))
    default_fmt = index.get("hash-format", "sha256")

    expected = set()          # install-relative paths the pack accounts for
    problems, notes = [], []
    checked = skipped_optional = 0

    for entry in index.get("files", []):
        rel = Path(entry["file"])
        if entry.get("metafile"):
            meta = tomllib.loads((pack / rel).read_text(encoding="utf-8"))
            dest = rel.parent / meta["filename"]
            meta_side = meta.get("side", "both")
            optional = meta.get("option", {}).get("optional", False)
            dl = meta.get("download", {})
            fmt, want = dl.get("hash-format"), dl.get("hash")
        else:
            dest, meta_side, optional = rel, "both", False
            fmt, want = entry.get("hash-format", default_fmt), entry.get("hash")

        target = inst / dest
        if meta_side == other:
            if target.exists():
                problems.append(f"WRONG SIDE  {dest} is {other}-only but present in the {side} install")
            continue
        expected.add(dest.as_posix())
        if not target.exists():
            if optional:
                skipped_optional += 1
            else:
                problems.append(f"MISSING     {dest}")
            continue
        checked += 1
        if entry.get("preserve") and not entry.get("metafile"):
            continue  # players may edit these on purpose
        if want and fmt:
            got = digest(target, fmt)
            if got is None:
                notes.append(f"unverifiable hash format {fmt}: {dest}")
            elif got != want:
                problems.append(f"HASH        {dest} ({fmt} {got[:12]}... != {want[:12]}...)")

    extras = []
    for d in ("mods", "resourcepacks"):
        base = inst / d
        if base.is_dir():
            for p in sorted(base.iterdir()):
                rel = p.relative_to(inst).as_posix()
                if p.is_file() and rel not in expected and not p.name.endswith(".disabled"):
                    extras.append(rel)

    print(f"verify[{side}]: {checked} files checked, {skipped_optional} optional absent, "
          f"{len(problems)} problems, {len(extras)} unknown files in mods/resourcepacks")
    for p in problems:
        print("  " + p)
    for e in extras:
        print(f"  EXTRA       {e}")
    for n in notes[:5]:
        print("  note: " + n)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
