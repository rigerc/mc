#!/usr/bin/env python3
"""Detect a pack's backend and print its metadata as JSON.

usage: pack_backend.py [<pack dir> | <repo root>] [--pack <id>]

A pack is either a packwiz pack (`pack.toml`) or a Riven pack (`riven.json`).
A folder holding both markers is an error, never a merge. With a repo root
(folder holding `packs/<id>/`), the pack defaults to the only one present, or
must be named with `--pack`. Skills do not call this script: they stay
standalone and detect the markers themselves.

Output keys:
    id, dir, backend, name, version, minecraft, loader, loader_version,
    config_root, mods_dir, ignored

Exit codes: 0 ok, 2 usage / missing or doubled marker.
"""

import argparse
import json
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11
    tomllib = None

MARKERS = {"packwiz": "pack.toml", "riven": "riven.json"}
LOADERS = ("neoforge", "forge", "fabric", "quilt")


class PackError(Exception):
    """Usage or layout problem; the message is printed as-is."""


def _need_tomllib():
    if tomllib is None:
        raise PackError("Python 3.11+ is required (tomllib)")


def backend_of(pack_dir):
    """'packwiz', 'riven', or None; both markers is an error."""
    found = [name for name, marker in MARKERS.items() if (pack_dir / marker).is_file()]
    if len(found) > 1:
        raise PackError(
            "%s holds both pack.toml and riven.json; a pack is one backend or the other"
            % pack_dir
        )
    return found[0] if found else None


def _pick_pack_dir(target, pack_id):
    target = target.resolve()
    if backend_of(target):
        if pack_id and pack_id != target.name:
            raise PackError("%s is a pack (%s), not a repo root" % (target, target.name))
        return target
    packs = target / "packs"
    if not packs.is_dir():
        raise PackError("%s has no pack.toml/riven.json and no packs/ folder" % target)
    candidates = []
    for child in sorted(packs.iterdir()):
        if child.is_dir() and backend_of(child):
            candidates.append(child)
    if pack_id:
        chosen = packs / pack_id
        if not chosen.is_dir():
            raise PackError("no pack %r under %s" % (pack_id, packs))
        if not backend_of(chosen):
            raise PackError("%s has no pack.toml or riven.json" % chosen)
        return chosen
    if not candidates:
        raise PackError("no pack with pack.toml or riven.json under %s" % packs)
    if len(candidates) > 1:
        raise PackError(
            "%s holds several packs (%s); name one with --pack"
            % (packs, ", ".join(c.name for c in candidates))
        )
    return candidates[0]


def read_pack(pack_dir, pack_id=None):
    pack_dir = _pick_pack_dir(Path(pack_dir), pack_id)
    backend = backend_of(pack_dir)
    if backend is None:
        raise PackError("%s has no pack.toml or riven.json" % pack_dir)
    if backend == "packwiz":
        meta = _read_packwiz(pack_dir)
    else:
        meta = _read_riven(pack_dir)
    meta.update(
        {
            "id": pack_dir.name,
            "dir": str(pack_dir),
            "backend": backend,
            "ignored": _ignored(backend),
        }
    )
    return meta


def _read_packwiz(pack_dir):
    _need_tomllib()
    data = tomllib.loads((pack_dir / "pack.toml").read_text(encoding="utf-8"))
    versions = data.get("versions") or {}
    loader = next((name for name in LOADERS if name in versions), "")
    return {
        "name": data.get("name", ""),
        "version": data.get("version", ""),
        "minecraft": versions.get("minecraft", ""),
        "loader": loader,
        "loader_version": versions.get(loader, ""),
        "config_root": str(pack_dir),
        "mods_dir": str(pack_dir / "mods"),
    }


def _read_riven(pack_dir):
    data = json.loads((pack_dir / "riven.json").read_text(encoding="utf-8"))
    load = data.get("loader") or {}
    if not isinstance(load, dict) or not load.get("type"):
        raise PackError("%s/riven.json has no loader.type" % pack_dir)
    return {
        "name": data.get("name", ""),
        "version": data.get("version", ""),
        "minecraft": data.get("minecraft", ""),
        "loader": load.get("type", ""),
        "loader_version": load.get("version", ""),
        "config_root": str(pack_dir / "overrides" / "common"),
        "mods_dir": str(pack_dir / "local"),
    }


def _ignored(backend):
    if backend == "packwiz":
        return ["*.zip", "*.mrpack"]
    return ["dist/", "exports/", ".riven/"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Detect a pack backend and print JSON metadata")
    parser.add_argument("target", nargs="?", default=".", help="pack folder or repo root (default: .)")
    parser.add_argument("--pack", help="pack id under <root>/packs/")
    args = parser.parse_args(argv)
    try:
        meta = read_pack(args.target, args.pack)
    except PackError as exc:
        print("pack_backend: %s" % exc, file=sys.stderr)
        return 2
    json.dump(meta, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
