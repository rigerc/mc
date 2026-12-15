#!/usr/bin/env python3
"""Quality metrics for a quest_graph.json built from a JEI export.

    python3 graph_metrics.py <quest_graph.json> [--offline-graph <graph.offline.json>]
                             [-o graph_metrics.json] [--text graph_metrics.txt]

Reports, as JSON plus a short text:
  - recipes per category (loaded production recipes) and categories JEI listed
  - categories missing from the classification table (default production)
  - the unknown-tier watchlist: inventory items with no tier (junk-filtered),
    counted per mod (top 50) with sample ids
  - JEI-vs-offline diff when an offline (jar scan) graph is given: items
    craftable in one source but not the other (counts per mod) and outputs
    whose ingredient sets differ between the two (sample of 30)
Scratch output belongs under quests/.work/<pack>/.
"""

import argparse
import json
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import is_junk  # noqa: E402

WATCH_MODS = 50
DIFF_SAMPLE = 30


def _all_items(graph):
    return {i for ids in (graph.get("items") or {}).values() for i in ids}


def _item_craftable(graph):
    return {c for c in graph.get("craftable") or [] if not c.startswith("fluid:")}


def category_metrics(graph):
    cov = graph.get("coverage") or {}
    cats = graph.get("categories") or {}
    return {
        "recipes_per_category": cov.get("recipes_by_category") or {},
        "categories_by_kind": cov.get("categories_by_kind") or {},
        "unclassified_categories": cov.get("unclassified_categories") or [],
        "unclassified_recipe_count": sum(
            (cats.get(u) or {}).get("recipe_count", 0) for u in cov.get("unclassified_categories") or []
        ),
        "merged_duplicate_recipes": cov.get("merged_duplicate_recipes") or {},
        "display_recipes_skipped": cov.get("display_recipes_skipped", 0),
        "any_of_capped": cov.get("any_of_capped", 0),
    }


def unknown_tier_watchlist(graph, top=WATCH_MODS):
    tiers = graph.get("tiers") or {}
    loot = graph.get("obtainable_from_loot") or {}
    world = graph.get("world_sources") or {}
    by_mod = defaultdict(list)
    for ns, ids in (graph.get("items") or {}).items():
        for i in ids:
            if i not in tiers and not is_junk(i):
                by_mod[ns].append(i)
    rows = []
    for ns, ids in by_mod.items():
        rows.append(
            {
                "mod": ns,
                "unknown": len(ids),
                "of": len((graph.get("items") or {}).get(ns, ())),
                "loot_or_world_only": sum(1 for i in ids if i in loot or i in world),
                "sample": sorted(ids)[:5],
            }
        )
    rows.sort(key=lambda r: (-r["unknown"], r["mod"]))
    return {"total_unknown": sum(len(v) for v in by_mod.values()), "mods": rows[:top]}


def _direct_ingredients(graph):
    """output item -> set of direct item ids / "#tag" ingredients over all its
    recipes (fluids and any_of groups are JEI-only and skipped)."""
    out = defaultdict(set)
    for r in graph.get("recipes") or []:
        res = r.get("result_item")
        if not res or res.startswith("fluid:") or not r.get("conditions_met", 1):
            continue
        for i in r.get("ingredients") or []:
            if i["kind"] == "item":
                out[res].add(i["value"])
            elif i["kind"] == "tag":
                out[res].add("#" + i["value"])
    return out


def offline_diff(jei_graph, offline_graph, sample=DIFF_SAMPLE):
    jc, oc = _item_craftable(jei_graph), _item_craftable(offline_graph)
    only_jei, only_off = jc - oc, oc - jc

    def per_mod(ids):
        return dict(Counter(i.split(":", 1)[0] for i in ids).most_common())

    jedges, oedges = _direct_ingredients(jei_graph), _direct_ingredients(offline_graph)
    differing = []
    for out in sorted(set(jedges) & set(oedges)):
        a, b = jedges[out], oedges[out]
        if a != b:
            differing.append((len(a ^ b), out, a, b))
    differing.sort(key=lambda r: (-r[0], r[1]))
    stride = max(1, len(differing) // sample)
    picked = differing[::stride][:sample]
    return {
        "craftable_jei": len(jc),
        "craftable_offline": len(oc),
        "craftable_both": len(jc & oc),
        "only_in_jei": len(only_jei),
        "only_in_offline": len(only_off),
        "only_in_jei_per_mod": per_mod(only_jei),
        "only_in_offline_per_mod": per_mod(only_off),
        "outputs_in_both": len(set(jedges) & set(oedges)),
        "compared_by": "direct item and #tag ingredients per output, all recipes",
        "outputs_with_different_ingredients": len(differing),
        "different_ingredient_sample": [
            {
                "output": out,
                "only_jei": sorted(a - b)[:6],
                "only_offline": sorted(b - a)[:6],
            }
            for _n, out, a, b in picked
        ],
    }


def compute(jei_graph, offline_graph=None):
    out = {
        "source": jei_graph.get("source"),
        "recipes": len(jei_graph.get("recipes") or []),
        "items": len(_all_items(jei_graph)),
        "tiers": len(jei_graph.get("tiers") or {}),
        "categories": category_metrics(jei_graph),
        "unknown_tier_watchlist": unknown_tier_watchlist(jei_graph),
    }
    if offline_graph is not None:
        out["jei_vs_offline"] = offline_diff(jei_graph, offline_graph)
    return out


def render_text(m):
    c = m["categories"]
    lines = [
        "graph: source=%s | %d recipes | %d items | %d tiers" % (m["source"], m["recipes"], m["items"], m["tiers"]),
        "categories by kind: %s | display recipes skipped: %s | any_of capped: %s"
        % (c["categories_by_kind"], c["display_recipes_skipped"], c["any_of_capped"]),
        "recipes per category (top 15): %s"
        % ", ".join("%s=%d" % kv for kv in list(c["recipes_per_category"].items())[:15]),
        "merged duplicate recipes: %s" % (c["merged_duplicate_recipes"] or "none"),
        "categories not in the classification table (default production, %d recipes): %s"
        % (c["unclassified_recipe_count"], ", ".join(c["unclassified_categories"]) or "none"),
    ]
    w = m["unknown_tier_watchlist"]
    lines.append("unknown-tier items (junk-filtered): %d; top mods:" % w["total_unknown"])
    for r in w["mods"][:12]:
        lines.append("  %-28s %5d of %-5d e.g. %s" % (r["mod"], r["unknown"], r["of"], ", ".join(r["sample"][:3])))
    d = m.get("jei_vs_offline")
    if d:
        lines.append(
            "jei vs offline: craftable jei=%d offline=%d both=%d | only jei=%d only offline=%d"
            % (d["craftable_jei"], d["craftable_offline"], d["craftable_both"], d["only_in_jei"], d["only_in_offline"])
        )
        lines.append("  only in jei, per mod: %s" % ", ".join("%s=%d" % kv for kv in list(d["only_in_jei_per_mod"].items())[:10]))
        lines.append("  only in offline, per mod: %s" % ", ".join("%s=%d" % kv for kv in list(d["only_in_offline_per_mod"].items())[:10]))
        lines.append(
            "  outputs in both with different ingredients: %d of %d"
            % (d["outputs_with_different_ingredients"], d["outputs_in_both"])
        )
        for s in d["different_ingredient_sample"][:5]:
            lines.append("    %s: jei+ %s | offline+ %s" % (s["output"], s["only_jei"][:3], s["only_offline"][:3]))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("graph", help="JEI-built quest_graph.json")
    ap.add_argument("--offline-graph", default=None, help="jar-scan graph to diff against")
    ap.add_argument("-o", "--out", required=True, help="metrics JSON path (e.g. quests/.work/<pack>/graph_metrics.json)")
    ap.add_argument("--text", default=None, help="short text report path (default: <out>.txt)")
    args = ap.parse_args()
    graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
    offline = json.loads(Path(args.offline_graph).read_text(encoding="utf-8")) if args.offline_graph else None
    m = compute(graph, offline)
    Path(args.out).write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    text = render_text(m)
    text_path = Path(args.text) if args.text else Path(args.out).with_suffix(".txt")
    text_path.write_text(text, encoding="utf-8")
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
