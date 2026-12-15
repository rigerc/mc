#!/usr/bin/env python3
"""Verify an installed game/server directory against a Riven pack.

usage: verify_riven.py <pack_dir> <install_dir> <client|server> [--groups g1,g2]

Checks every file the pack installs for that side:
  * content entries from riven.json (skips disabled entries and entries whose optional group is off)
  * files under overrides/{common,client,server}/ (honours files.ignore, side by folder)
  * each file exists and its hash matches (sha512, else sha1; overrides are hashed from disk)
  * files for the other side are absent
  * preserve globs are present but not hashed (players edit them on purpose)
Reports unknown files in mods/, resourcepacks/ and shaderpacks/. Exit code 1 on any failure.

Optional groups: the installer enables only groups marked `"default": true` unless `--groups` names
more (comma or space separated). Pass the same groups the install used.
A file the player switched off (`<name>.disabled`, the suffix Riven uses) counts as present.
"""
import hashlib
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

SCAN_DIRS = ("mods", "resourcepacks", "shaderpacks")
SCOPES = ("common", "client", "server")
DISABLED = ".disabled"


def digest(path: Path, fmt: str) -> str:
    h = hashlib.new(fmt)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def glob_matches(pattern: str, path: str) -> bool:
    """Riven's glob: `*` and `?` stay inside a segment, `**` spans segments (glob.rs)."""
    pat, parts = tuple(pattern.split("/")), tuple(path.split("/"))

    @lru_cache(maxsize=None)
    def walk(i: int, j: int) -> bool:
        if i == len(pat):
            return j == len(parts)
        if pat[i] == "**":
            return any(walk(i + 1, k) for k in range(j, len(parts) + 1))
        if j == len(parts):
            return False
        return segment(pat[i], parts[j]) and walk(i + 1, j + 1)

    def segment(p: str, name: str) -> bool:
        pi = ni = star = mark = 0
        star = -1
        while ni < len(name):
            if pi < len(p) and p[pi] in ("?", name[ni]):
                pi, ni = pi + 1, ni + 1
            elif pi < len(p) and p[pi] == "*":
                star, mark = pi, ni
                pi += 1
            elif star >= 0:
                pi, mark = star + 1, mark + 1
                ni = mark
            else:
                return False
        while pi < len(p) and p[pi] == "*":
            pi += 1
        return pi == len(p)

    return walk(0, 0)


class Globs:
    def __init__(self, patterns):
        self.patterns = [p for p in patterns if p]

    def match(self, rel: str) -> bool:
        return any(glob_matches(p, rel) for p in self.patterns)


def parse_args(argv):
    if len(argv) < 3 or argv[2] not in ("client", "server"):
        print(__doc__)
        sys.exit(2)
    pack, inst, side = Path(argv[0]), Path(argv[1]), argv[2]
    groups, rest = [], argv[3:]
    while rest:
        a = rest.pop(0)
        if a == "--groups" and rest:
            groups += [g for g in re.split(r"[,\s]+", rest.pop(0)) if g]
        elif a.startswith("--groups="):
            groups += [g for g in re.split(r"[,\s]+", a.split("=", 1)[1]) if g]
        else:
            print(f"verify_riven: unknown argument: {a}", file=sys.stderr)
            print(__doc__)
            sys.exit(2)
    return pack, inst, side, set(groups)


def main() -> int:
    pack, inst, side, extra_groups = parse_args(sys.argv[1:])
    other = "server" if side == "client" else "client"
    try:
        data = json.loads((pack / "riven.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"verify_riven: {pack} has no riven.json", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"verify_riven: {pack}/riven.json is not valid JSON: {exc}", file=sys.stderr)
        return 2

    rules = data.get("files") or {}
    ignore = Globs(rules.get("ignore") or [])
    preserve = Globs(rules.get("preserve") or [])
    known_groups = {g.get("id") for g in data.get("groups") or []}
    groups = {g.get("id") for g in data.get("groups") or [] if g.get("default")} | extra_groups

    records = []    # (path, side, hashes, preserve, origin)
    problems, notes = [], []
    group_off = 0

    local_sources = {(e.get("source") or {}).get("path")
                     for e in data.get("content") or []
                     if (e.get("source") or {}).get("type") == "local"}
    content_paths = set()

    for entry in data.get("content") or []:
        if entry.get("disabled"):
            group_off += 1
            continue
        path = (entry.get("file") or {}).get("path")
        if not path:
            notes.append(f"content entry without a file path: {entry.get('id', '?')}")
            continue
        group = entry.get("group")
        if group and group not in groups:
            group_off += 1
            if group not in known_groups:
                notes.append(f"entry '{entry.get('id', path)}' is in undefined group '{group}'; it is never installed")
            continue
        content_paths.add(path)
        records.append((path, entry.get("side", "both"), (entry.get("file") or {}).get("hashes") or {},
                        preserve.match(path), f"content entry '{entry.get('id', path)}'"))

    # Overrides are merged the way riven-build does it: a scope-specific file wins over common for
    # its side, equal content on both sides ships once, different content ships as two entries.
    for path, scopes in sorted(collect_overrides(pack, ignore, local_sources).items()):
        if path in content_paths:
            problems.append(f"CONFLICT    {path}: a content entry and an override both install it "
                            "(riven export fails on this)")
            continue
        common = scopes.get("common")
        for_client = scopes.get("client") or common
        for_server = scopes.get("server") or common
        keep = preserve.match(path)
        if for_client and for_server and for_client[0] == for_server[0]:
            records.append((path, "both", for_client[0], keep, for_client[1]))
        else:
            if for_client:
                records.append((path, "client", for_client[0], keep, for_client[1]))
            if for_server:
                records.append((path, "server", for_server[0], keep, for_server[1]))

    by_path = {}
    for rec in records:
        by_path.setdefault(rec[0], []).append(rec)

    checked = 0
    for path, recs in sorted(by_path.items()):
        applicable = [r for r in recs if r[1] in ("both", side)]
        wrong = [r for r in recs if r[1] == other]
        target = inst / path
        if len(applicable) > 1:
            problems.append(f"CONFLICT    {path}: {len(applicable)} entries install it on the {side} side")
            continue
        if applicable:
            _, _, hashes, keep, origin = applicable[0]
            found = target if target.exists() else target.with_name(target.name + DISABLED)
            if not found.exists():
                problems.append(f"MISSING     {path}  (from {origin})")
                continue
            checked += 1
            if keep or found != target:
                continue
            fmt = "sha512" if hashes.get("sha512") else "sha1" if hashes.get("sha1") else None
            if not fmt:
                notes.append(f"no hash to verify: {path}")
                continue
            want, got = hashes[fmt], digest(target, fmt)
            if got != want:
                problems.append(f"HASH        {path} ({fmt} {got[:12]}... != {want[:12]}...)")
        elif wrong:
            if target.exists() or target.with_name(target.name + DISABLED).exists():
                problems.append(f"WRONG SIDE  {path} is {other}-only ({wrong[0][4]}) but present in the {side} install")

    extras = []
    known = set(by_path)
    for d in SCAN_DIRS:
        base = inst / d
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            rel = p.relative_to(inst).as_posix()
            if p.is_file() and rel not in known and not p.name.endswith(DISABLED):
                extras.append(rel)

    print(f"verify[{side}]: {checked} files checked, {group_off} optional/disabled entries off, "
          f"{len(problems)} problems, {len(extras)} unknown files in {'/'.join(SCAN_DIRS)}")
    for p in problems:
        print("  " + p)
    for e in extras:
        print(f"  EXTRA       {e}")
    for n in notes[:5]:
        print("  note: " + n)
    return 1 if problems else 0


def collect_overrides(pack: Path, ignore: Globs, local_sources: set) -> dict:
    """Install path -> {scope: (sha512 hashes, origin)} for overrides/{common,client,server}."""
    out = {}
    for scope in SCOPES:
        base = pack / "overrides" / scope
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(base).as_posix()
            if ignore.match(rel) or f"overrides/{scope}/{rel}" in local_sources:
                continue
            out.setdefault(rel, {})[scope] = ({"sha512": digest(p, "sha512")}, f"overrides/{scope}/{rel}")
    return out


if __name__ == "__main__":
    sys.exit(main())
