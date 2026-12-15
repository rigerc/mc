#!/usr/bin/env python3
"""Print a mod's tier-sorted reward palette from a quest_graph.json.

Usage:
    python3 palette.py <quest_graph.json> --list
    python3 palette.py <quest_graph.json> <modid> [max_tier] [--all]

Reads the graph JSON produced by pack_graph.py and prints the named mod's
items ranked by progression tier (craft depth raised by machine/heat/dimension gates; falls back to craft depth) with display names, so a chapter's
reward palette can be planned from ~50 compact names instead of scanning the
full 20k-item inventory. Junk-blacklisted items are hidden unless --all is
given; items with no recipe-graph tier print under `?` (loot-only or
unresolvable) and are kept in the listing.

Use this during workflow step 6 (fill in objectives and rewards): pick
rewards from the tier window that matches each quest's depth.
"""

import argparse
import json
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import is_junk  # noqa: E402  (single shared junk blacklist)
import graph_model as gm  # noqa: E402


def main():
    ap = argparse.ArgumentParser(
        description="Print a mod's tier-sorted palette from quest_graph.json"
    )
    ap.add_argument("graph", help="quest_graph.json from pack_graph.py")
    ap.add_argument("modid", nargs="?", help="mod namespace, e.g. oritech")
    ap.add_argument(
        "max_tier",
        nargs="?",
        type=int,
        default=None,
        help="only show items at or below this tier",
    )
    ap.add_argument("--list", action="store_true", help="list namespaces, then exit")
    ap.add_argument("--all", action="store_true", help="include junk-blacklisted items")
    args = ap.parse_args()

    try:
        graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
    except Exception as e:
        print("error: could not load %s: %s" % (args.graph, e), file=sys.stderr)
        return 2

    items = graph.get("items") or {}
    # progression_tier (machine/heat/dimension gated) when present, else craft depth
    tiers = graph.get("progression_tier") or graph.get("tiers") or {}
    craft = graph.get("tiers") or {}
    gates = graph.get("progression_gate") or {}
    machines = graph.get("machines") or {}
    keep = gm.colour_defaults(i for ids in items.values() for i in ids)
    names = graph.get("display_names") or {}
    loot_only = graph.get("obtainable_from_loot") or {}

    if args.list:
        for ns in sorted(items, key=lambda n: -len(items[n])):
            print("%6d  %s" % (len(items[ns]), ns))
        return 0

    if not args.modid:
        print("error: give a modid (see --list) or use --list", file=sys.stderr)
        return 2

    ns = args.modid
    if ns not in items:
        close = [n for n in items if ns in n]
        print(
            "error: no items for %r in the graph%s"
            % (ns, " (close: %s)" % ", ".join(close[:5]) if close else ""),
            file=sys.stderr,
        )
        return 2

    rows = []
    for iid in items[ns]:
        if not args.all and is_junk(iid, keep):
            continue
        t = tiers.get(iid)
        rows.append((t, iid))
    rows.sort(key=lambda r: (r[0] if r[0] is not None else 999, r[1]))

    shown = 0
    print("# %s: %d items%s" % (ns, len(rows), "" if args.all else " (junk-filtered)"))
    for t, iid in rows:
        if args.max_tier is not None and t is not None and t > args.max_tier:
            continue
        label = "?" if t is None else str(t)
        note = (
            ""
            if t is not None
            else ("  [loot-only]" if iid in loot_only else "  [no recipe path]")
        )
        disp = names.get(iid, "")
        extra = ""
        if t is not None and craft.get(iid) is not None and craft[iid] != t:
            extra += "  [craft %s]" % craft[iid]
        g = gates.get(iid) or {}
        gbits = [g[k] for k in ("machine", "heat_machine") if g.get(k)]
        if g.get("dimension"):
            gbits.append(g["dimension"])
        if gbits:
            extra += "  [gate: %s]" % ", ".join(gbits)
        if iid in machines:
            extra += "  [machine]"
        print("%3s  %-42s %s%s%s" % (label, iid, disp, note, extra))
        shown += 1
    if args.max_tier is not None:
        print("# (%d shown at tier <= %d)" % (shown, args.max_tier))
    return 0


if __name__ == "__main__":
    sys.exit(main())
