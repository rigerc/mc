#!/usr/bin/env python3
"""Offline checks of a Riven pack that `riven check` does not make. Read-only.

Usage: pack_audit.py [PACK_DIR] [--json]
Exit status: 0 no errors, 1 errors found, 2 riven.json unreadable.
"""
import hashlib
import json
import sys
from pathlib import Path

SIDES = ("client", "server")


def covers(side, install):
    return side in ("both", install)


def audit(root, pack):
    errors, warnings, info = [], [], []
    content = pack.get("content", [])
    groups = {g["id"]: g for g in pack.get("groups", [])}
    by_id, paths = {}, {}
    for e in content:
        if e["id"] in by_id:
            errors.append(f"duplicate entry id `{e['id']}`")
        by_id[e["id"]] = e
        path = e["file"]["path"]
        if path in paths:
            errors.append(f"`{e['id']}` and `{paths[path]}` both install `{path}`")
        paths[path] = e["id"]

    required_by = {e["id"]: [] for e in content}
    for e in content:
        if e.get("group") and e["group"] not in groups:
            errors.append(f"`{e['id']}` is in undefined group `{e['group']}`")
        for dep_id in e.get("requires", []):
            dep = by_id.get(dep_id)
            if dep is None:
                errors.append(f"`{e['id']}` requires unknown entry `{dep_id}`")
                continue
            required_by[dep_id].append(e)
            if e.get("disabled"):
                continue
            if dep.get("disabled"):
                errors.append(f"`{e['id']}` requires `{dep_id}`, which is disabled")
            group = dep.get("group")
            if group and group != e.get("group"):
                default = groups.get(group, {}).get("default", False)
                text = f"`{e['id']}` requires `{dep_id}`, which is only installed with group `{group}`"
                (warnings if default else errors).append(text)
            for side in SIDES:
                if covers(e["side"], side) and not covers(dep["side"], side):
                    warnings.append(
                        f"`{e['id']}` installs on the {side} but its dependency `{dep_id}` does not"
                    )

    # Reachability from explicit entries, as Riven computes orphans.
    needed = set()
    stack = [e["id"] for e in content if e.get("reason") == "explicit"]
    while stack:
        current = stack.pop()
        if current in by_id and current not in needed:
            needed.add(current)
            stack.extend(by_id[current].get("requires", []))

    for e in content:
        if e.get("reason") != "dependency":
            continue
        parents = required_by[e["id"]]
        if e["id"] not in needed:
            warnings.append(f"`{e['id']}` is an orphaned dependency")
        elif not e.get("group") and parents and all(p.get("group") for p in parents):
            names = ", ".join(sorted({p["group"] for p in parents}))
            warnings.append(
                f"`{e['id']}` is always installed although only optional content ({names}) requires it"
            )

    for e in content:
        source = e["source"]
        if source["type"] != "local" or e.get("disabled"):
            continue
        file = root / source["path"]
        if not file.is_file():
            errors.append(f"`{e['id']}`: local file `{source['path']}` is missing")
            continue
        expected = e["file"]["hashes"].get("sha512")
        if expected and hashlib.sha512(file.read_bytes()).hexdigest() != expected.lower():
            errors.append(
                f"`{e['id']}`: `{source['path']}` changed; run `riven update {e['id']}` (unpin first if pinned)"
            )

    local_sources = {e["source"]["path"] for e in content if e["source"]["type"] == "local"}
    for scope in ("common", "client", "server"):
        base = root / "overrides" / scope
        if not base.is_dir():
            continue
        for file in sorted(base.rglob("*")):
            relative = file.relative_to(base).as_posix()
            if file.is_symlink():
                errors.append(f"`overrides/{scope}/{relative}` is a symlink; the build refuses it")
            elif file.is_file() and relative in paths:
                if f"overrides/{scope}/{relative}" not in local_sources:
                    errors.append(
                        f"`overrides/{scope}/{relative}` collides with entry `{paths[relative]}`"
                    )

    for key in ("preserve", "ignore"):
        for pattern in pack.get("files", {}).get(key, []):
            if pattern.startswith(("overrides/", "/")):
                errors.append(
                    f"files.{key} `{pattern}` never matches; write it relative to the game directory"
                )

    if (root / "dist" / "releases" / f"{pack['version']}.json").is_file():
        info.append(f"version {pack['version']} is already built; bump before building changes")

    active = [e for e in content if not e.get("disabled")]
    for side in SIDES:
        here = [e for e in active if covers(e["side"], side)]
        base = sum(1 for e in here if not e.get("group"))
        extra = "".join(
            f", +{sum(1 for e in here if e.get('group') == g)} with `{g}`"
            f" ({'on' if groups[g].get('default') else 'off'} by default)"
            for g in sorted(groups)
        )
        info.append(f"{side}: {base} entries always{extra}")

    return {"errors": errors, "warnings": warnings, "info": info}


def main():
    args = [a for a in sys.argv[1:] if a != "--json"]
    root = Path(args[0] if args else ".").resolve()
    try:
        pack = json.loads((root / "riven.json").read_text(encoding="utf-8"))
        report = audit(root, pack)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"cannot audit {root / 'riven.json'}: {error!r}", file=sys.stderr)
        return 2
    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
    else:
        for level in ("errors", "warnings", "info"):
            for line in report[level]:
                print(f"{level.rstrip('s')}: {line}")
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
