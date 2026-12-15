#!/usr/bin/env python3
"""Compact, read-only discovery for quest authoring.

    discover.py status <pack-or-instance> [--chapter NAME]
    discover.py mods <quest_graph.json> [modid] [--filter TEXT]
    discover.py find <quest_graph.json> <words...> [--mod NS]
    discover.py item <quest_graph.json> <item_id>

Run `status` first: it reports the pack, the existing book and plan, whether
the graph can be reused, and the scan command if it cannot. The other commands
answer questions from the graph without loading it into context.
"""

import argparse
import json
import shlex
import statistics
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jei_source as jei  # noqa: E402
import pack_graph as pg  # noqa: E402
import packwiz_resolve as pwz  # noqa: E402
import riven_resolve as rvn  # noqa: E402
from validate import (  # noqa: E402
    chapter_id, find_questlog_dir, is_junk, load_book, norm_type,
)
from discover_common import (  # noqa: E402,F401  (shared with the other quest skill)
    short,
    more,
    load_graph,
    locate,
    graph_state,
    locate_riven,
    pack_line,
    stage_section,
    stage_outdated,
    mtime,
    cmd_mods,
    cmd_find,
    _ingredient_has,
    _ingredient_label,
    cmd_item,
)


# ---------------------------------------------------------------- status

def summarize_book(label, qdir, only_chapter):
    quests, chapters, broken = load_book(qdir)
    print("\n%s: %s" % (label, qdir))
    print("  %d quests, %d chapter files%s" % (
        len(quests), len(chapters), ", %d UNPARSEABLE" % len(broken) if broken else ""))
    for message in broken[:5]:
        print("  ! %s" % message)
    grouped = {cid: [] for cid in chapters}
    for qid, q in quests.items():
        if isinstance(q, dict):
            grouped.setdefault(chapter_id(q), []).append((qid, q))
    for cid, members in sorted(grouped.items()):
        if only_chapter and only_chapter.split(":")[-1] != cid.split(":")[-1]:
            continue
        chapter = chapters.get(cid)
        orders, lengths = [], []
        kinds = {"objectives": Counter(), "rewards": Counter()}
        status = Counter()
        for _qid, q in members:
            if isinstance(q.get("sort_order"), (int, float)):
                orders.append(q["sort_order"])
            lengths.append(len(str(q.get("description") or "")))
            if q.get("status"):
                status[str(q["status"])] += 1
            for field, counter in kinds.items():
                for entry in q.get(field) or []:
                    if isinstance(entry, dict):
                        default = "item" if field == "rewards" else "?"
                        counter[norm_type(entry.get("type", default)).split(":")[-1]] += 1
        facts = ["%d quests" % len(members)]
        if chapter is None:
            facts.append("NO CHAPTER FILE")
        if orders:
            facts.append("sort %g-%g" % (min(orders), max(orders)))
        if lengths:
            facts.append("median description %d chars" % statistics.median(lengths))
        if status:
            facts.append("status " + " ".join("%s=%d" % kv for kv in sorted(status.items())))
        print("  %s: %s" % (cid, ", ".join(facts)))
        for field, counter in kinds.items():
            if counter:
                print("    %s: %s" % (field, ", ".join("%s x%d" % kv for kv in counter.most_common(5))))
        if only_chapter:
            for qid, q in sorted(members, key=lambda m: (str(m[1].get("sort_order", "")).zfill(8), m[0])):
                print("    %s | %s | %s | %s" % (
                    q.get("sort_order", "-"), qid, short(q.get("title") or q.get("name"), 40),
                    q.get("status", "-")))


def cmd_status(args):
    root, pack_root, mods_dir, repo = locate(args.target)
    riven_root = None if pack_root else locate_riven(root)
    pack_id = root.name
    work = repo / "quests" / ".work" / pack_id if repo else None
    if args.graph:
        graph_path = Path(args.graph)
    elif work:
        graph_path = work / "quest_graph.json"
    elif pack_root:
        graph_path = pwz.default_stage_dir(pack_root) / "quest_graph.json"
    elif riven_root:
        graph_path = rvn.default_stage_dir(riven_root, "both") / "quest_graph.json"
    else:
        graph_path = pg._default_out(root)
    plan = Path(args.plan) if args.plan else (repo / "quests" / "questlog" / pack_id if repo else None)

    print(pack_line(root, pack_root, riven_root, mods_dir))

    kube = [root / "kubejs", mods_dir.parent / "kubejs"]
    if (pack_root or riven_root) and work:
        kube.append(work / "stage" / "instance" / "kubejs")
    kube = list(dict.fromkeys(kube))
    export_dir = Path(args.jei_export) if args.jei_export else (work / "jei_export" if work else graph_path.parent / "jei_export")
    staged_mods = work / "stage" / "instance" / "mods" if work else None
    jei_state = jei.freshness(export_dir, staged_mods if staged_mods and staged_mods.is_dir() else mods_dir)
    state, reasons, graph = graph_state(graph_path, pack_root, mods_dir, kube, export_dir, riven_root)
    print("graph: %s | %s%s" % (state.upper(), graph_path,
                              " (%s)" % "; ".join(reasons) if reasons else ""))
    counts = jei_state.get("counts") or {}
    print("jei export: %s | %s%s%s" % (
        jei_state["state"], export_dir,
        " | %s recipes, %s items, %s fluids" % (counts.get("recipes", "?"), counts.get("items", "?"), counts.get("fluids", "?"))
        if counts else "",
        " (%s)" % jei_state["reason"] if jei_state.get("reason") else ""))
    if jei_state["state"] != "FRESH":
        print("  export it (game must be able to start): mcdev export-recipes --pack %s" % pack_id)
    if graph:
        src = graph.get("source") or "jar"
        if src == "jei":
            note = " (JEI export: recipes as the game shows them)"
        elif graph.get("partial"):
            note = " - PARTIAL: jar scan only (no dynamic or KubeJS recipes)"
        else:
            note = " - PARTIAL: old-format jar graph, rescan"
        print("  graph source: %s%s" % (src, note))
        schema = graph.get("questlog_schema") or {}
        print("  questlog mod: %s" % (schema.get("version") or "found" if schema.get("jar") else "NOT FOUND"))
        unresolved = stage_section(graph).get("unresolved") or []
        if unresolved:
            print("  PARTIAL: not downloaded: %s" % ", ".join(u.get("filename") or u.get("id") or "?" for u in unresolved[:8]))
        if not (graph.get("inputs") or {}).get("vanilla_items"):
            print("  vanilla item IDs: cannot be fully verified (no vanilla lang file scanned)")

    scripts = [p for k in kube for p in (k / "server_scripts").rglob("*.js")]
    dumps = [p for k in kube for p in (k / "dumps").glob("recipes_*.json")]
    from_jei = bool(graph) and graph.get("source") == "jei"
    if scripts and from_jei:
        print("kubejs: %d server scripts; the JEI export already reflects their recipe changes" % len(scripts))
    elif scripts and not dumps:
        print("kubejs: %d server scripts, NO recipe dump: script recipe changes are invisible "
              "(export from JEI: mcdev export-recipes --pack %s)" % (len(scripts), pack_id))
    elif scripts and mtime(scripts) > mtime(dumps):
        print("kubejs: scripts are newer than the recipe dump, which may be out of date")

    for label, where in (("live book", root), ("plan", plan)):
        qdir = find_questlog_dir(where) if where and where.exists() else None
        if qdir:
            summarize_book(label, qdir, args.chapter)
        else:
            print("\n%s: none" % label)

    if state != "fresh":
        cmd = ["python3", str(HERE / "pack_graph.py"), str(root), "-o", str(graph_path)]
        if (pack_root or riven_root) and work:
            cmd += ["--stage", str(work / "stage")]
        used = (graph or {}).get("inputs", {}).get("dump_dir")
        found = used or (str(dumps[0].parent) if dumps else None)
        if found:
            cmd += ["--dump", found]
        vanilla = (graph or {}).get("inputs", {}).get("vanilla_dir")
        if vanilla:
            cmd += ["--vanilla-dir", vanilla]
        side = stage_section(graph).get("side")
        if side and side != "both":
            cmd += ["--side", side]
        if reasons == ["staged jars changed"]:
            cmd.append("--reuse-stage")
        print("\nnext, scan: %s" % " ".join(shlex.quote(c) for c in cmd))
    else:
        print("\nnext: reuse this graph, no scan needed")


# ---------------------------------------------------------------- graph queries

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("status", help="pack, book, plan and graph state")
    p.add_argument("target", help="pack or instance directory")
    p.add_argument("--graph", help="graph path, if not the default")
    p.add_argument("--plan", help="plan dir, if not quests/questlog/<id>")
    p.add_argument("--chapter", help="also list this chapter's quests")
    p.add_argument("--jei-export", help="JEI export dir, if not quests/.work/<id>/jei_export")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("mods", help="one line per mod, or one mod in full")
    p.add_argument("graph")
    p.add_argument("modid", nargs="?")
    p.add_argument("--filter", help="match id, name or description")
    p.add_argument("--all", action="store_true", help="include mods without items")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_mods)

    p = sub.add_parser("find", help="search items by ID or display name")
    p.add_argument("graph")
    p.add_argument("words", nargs="+")
    p.add_argument("--mod", help="restrict to one namespace")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("item", help="tier, recipes, uses and loot for one item")
    p.add_argument("graph")
    p.add_argument("item_id")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(func=cmd_item)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
