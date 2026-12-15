#!/usr/bin/env python3
"""Summarise the JSON that `riven import|check|export|install --json` prints (riven 1.3.x).

    riven_report.py import  <import.json>    entries by source, url/local/unmatched files
    riven_report.py check   <check.json>     exit 1 when riven reports issues or problems
    riven_report.py export  <export.json>    linked / embedded / skipped
    riven_report.py install <install.json>   installed / removed / kept

A JSON {"error": ...} (riven's error form) is printed and exits 2.
"""
import json
import sys
from collections import Counter


def say(msg):
    print(f"\033[1;34m[mcdev]\033[0m riven: {msg}")


def warn(msg):
    print(f"\033[1;33m[mcdev] riven: {msg}\033[0m", file=sys.stderr)


def short_list(items, limit=12):
    items = [i if isinstance(i, str) else json.dumps(i, separators=(",", ":"))[:160] for i in items]
    more = f" ... +{len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("import", "check", "export", "install"):
        sys.exit(__doc__)
    kind, path = sys.argv[1], sys.argv[2]
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        warn(f"cannot read {kind} output {path}: {e}")
        return 2
    if isinstance(data, dict) and "error" in data and len(data) == 1:
        warn(f"{kind} failed: {data['error']}")
        return 2

    if kind == "import":
        content = (data.get("project") or {}).get("content") or []
        by_source = Counter((c.get("source") or {}).get("type", "?") for c in content)
        overrides = data.get("overrides") or 0
        overrides = overrides if isinstance(overrides, int) else len(overrides)
        say(f"imported {len(content)} entries ({', '.join(f'{n} {s}' for s, n in by_source.most_common())}), "
            f"{overrides} override files")
        if data.get("url"):
            say(f"{len(data['url'])} entries became direct download links (CurseForge): {short_list(data['url'], 8)}")
        if data.get("local"):
            warn(f"{len(data['local'])} files kept as local jars: {short_list(data['local'])}")
        if data.get("unmatched"):
            warn(f"{len(data['unmatched'])} files riven could not identify: {short_list(data['unmatched'])}")
        return 0

    if kind == "check":
        issues, problems, unreadable = (data.get(k) or [] for k in ("issues", "problems", "unreadable"))
        for label, items in (("issue", issues), ("problem", problems)):
            for item in items:
                warn(f"{label}: {item if isinstance(item, str) else json.dumps(item, separators=(',', ':'))}")
        for item in unreadable:
            warn("unreadable jar: " + str(item).splitlines()[0])
        if issues or problems:
            warn(f"check: {len(issues)} issue(s), {len(problems)} problem(s), {len(unreadable)} unreadable")
            return 1
        say("check passed" + (f" ({len(unreadable)} jar(s) riven could not read)" if unreadable else ""))
        return 0

    if kind == "export":
        say(f"exported {data.get('path')}: {data.get('linked', 0)} linked, {data.get('embedded', 0)} embedded")
        if data.get("skipped"):
            warn(f"skipped: {short_list(data['skipped'])}")
        return 0

    say(f"installed version {data.get('version')}: {data.get('installed', 0)} files, "
        f"{data.get('removed', 0)} removed" + (" (no changes)" if data.get("updated") is False else ""))
    if data.get("kept"):
        say(f"kept (changed locally, marked preserve): {short_list(data['kept'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
