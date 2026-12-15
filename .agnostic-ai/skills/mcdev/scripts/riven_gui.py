#!/usr/bin/env python3
"""Helpers for mcdev's persistent Riven app instances (gui-add / gui-update).

  riven_gui.py instance <instance.json> --name N --mc V --loader-type T --loader-version V [--own-mods]
      Create a Riven instance.json (format 1, the shape Riven's own Instances::ensure writes), or,
      when it exists, bring its minecraft/loader in line with the pack (what Riven does itself when
      it updates a pack before Play). Name, own_mods, play time and launch overrides are kept.
      Prints created | synced | unchanged.
  riven_gui.py state <game dir> <pack file>
      Print key=value lines about the pack installed in <game dir>: installed, source, same_source,
      version, files, etag, file_sha, pending. `pending=1` when the file's sha256 differs from the
      installed etag (Riven applies it on the next Play). `riven status` cannot tell: it only looks
      for updates of http sources.
  riven_gui.py running <instance dir>
      Exit 0 and print the pid when running.json names a live process, else exit 1.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

SCHEMA = "https://raw.githubusercontent.com/BX-Team/Riven/master/schema/v1/instance.json"
FORMAT = 1


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".instance-", suffix=".json", dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def cmd_instance(args) -> int:
    path = Path(args.path)
    loader = {"type": args.loader_type, "version": args.loader_version}
    if not path.exists():
        data = {"$schema": SCHEMA, "format": FORMAT, "name": args.name, "minecraft": args.mc,
                "loader": loader, "overrides": {}}
        if args.own_mods:
            data["own_mods"] = True
        write_json(path, data)
        print("created")
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        print(f"{path}: not a Riven instance.json with format {FORMAT}", file=sys.stderr)
        return 2
    if data.get("minecraft") == args.mc and data.get("loader") == loader:
        print("unchanged")
        return 0
    data["minecraft"] = args.mc
    data["loader"] = loader
    write_json(path, data)
    print("synced")
    return 0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def same_path(a: str, b: str) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def cmd_state(args) -> int:
    game, pack_file = Path(args.game_dir), Path(args.pack_file)
    out = {"installed": "0", "source": "", "same_source": "0", "version": "", "files": "0",
           "etag": "", "file_sha": "", "pending": "0"}
    if pack_file.is_file():
        out["file_sha"] = sha256_file(pack_file)
    state_path = game / ".riven" / "state.json"
    if state_path.is_file():
        s = json.loads(state_path.read_text(encoding="utf-8"))
        out.update(installed="1", source=str(s.get("source", "")), version=str(s.get("version", "")),
                   files=str(len(s.get("files") or {})), etag=str(s.get("etag") or ""))
        if out["source"] and same_path(out["source"], str(pack_file)):
            out["same_source"] = "1"
        if out["same_source"] == "1" and out["file_sha"] and out["file_sha"] != out["etag"]:
            out["pending"] = "1"
    for k, v in out.items():
        print(f"{k}={v}")
    return 0


def cmd_running(args) -> int:
    path = Path(args.instance_dir) / "running.json"
    try:
        pid = int(json.loads(path.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return 1
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return 1
    except PermissionError:
        pass  # alive, owned by someone else
    print(pid)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("instance")
    i.add_argument("path")
    i.add_argument("--name", required=True)
    i.add_argument("--mc", required=True)
    i.add_argument("--loader-type", required=True)
    i.add_argument("--loader-version", required=True)
    i.add_argument("--own-mods", action="store_true")
    i.set_defaults(func=cmd_instance)
    s = sub.add_parser("state")
    s.add_argument("game_dir")
    s.add_argument("pack_file")
    s.set_defaults(func=cmd_state)
    r = sub.add_parser("running")
    r.add_argument("instance_dir")
    r.set_defaults(func=cmd_running)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
