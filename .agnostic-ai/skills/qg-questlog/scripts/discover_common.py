"""Graph queries shared by the quest skills' discover.py (qg-questlog, qg-boundless).

Kept byte-identical in both skills. Imports the skill-local pack_graph and validate.
"""

import json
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
from validate import is_junk  # noqa: E402


def short(text, width):
    text = " ".join(str(text or "").split())
    return text if len(text) <= width else text[: width - 3] + "..."

def more(total, limit):
    if total > limit:
        print("... %d more (raise --limit or narrow the query)" % (total - limit))

def load_graph(path):
    try:
        graph = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(graph, dict):
            raise ValueError("not a JSON object")
        return graph
    except (OSError, ValueError) as e:
        sys.exit("error: could not load %s: %s (run `status` for the scan command)" % (path, e))

def locate(target):
    """Return (game root, packwiz root or None, mods dir, repo root or None)."""
    root = Path(target).expanduser().resolve()
    if not root.exists():
        sys.exit("error: %s does not exist" % root)
    pack_root = pwz.find_pack_root(root)
    if pack_root:
        root = pack_root
    elif root.name == "mods":
        root = root.parent
    mods = root / "mods"
    for cand in (root, root / "minecraft", root / ".minecraft"):
        if (cand / "mods").is_dir():
            mods = cand / "mods"
            break
    repo = root.parent.parent if root.parent.name == "packs" else None
    return root, pack_root, mods, repo

def locate_riven(target):
    """Riven pack root (the dir holding riven.json) for a pack dir or riven.json, else None.
    Only the target itself counts: a Riven pack is never found by searching upward."""
    return rvn.find_pack_root(Path(target).expanduser().resolve(), search_up=0)


def stage_section(graph):
    """The graph's `packwiz` or `riven` staging section ({} for a plain instance)."""
    graph = graph or {}
    return graph.get("packwiz") or graph.get("riven") or {}


def pack_line(root, pack_root, riven_root, mods_dir):
    """The `pack: ...` status line for a packwiz pack, a Riven pack or a plain instance."""
    if pack_root:
        return "pack: %s | packwiz | %d mod metafiles" % (root, len(list(pwz._iter_metafiles(pack_root))))
    if riven_root:
        return "pack: %s | riven | %d content entries" % (root, len(rvn.load_mods(riven_root)))
    return "pack: %s | instance | %d jars in %s" % (root, len(list(mods_dir.glob("*.jar"))), mods_dir)


def stage_outdated(work, pack_root, riven_root=None):
    """Reason string when <work>/stage was staged from other pack content than the pack has now."""
    if not work or not (pack_root or riven_root):
        return ""
    name, current = ("packwiz_manifest.json", pwz.mods_signature(pack_root)) if pack_root else (
        "riven_manifest.json", rvn.mods_signature(riven_root))
    try:
        staged_sig = json.loads((Path(work) / "stage" / name).read_text(encoding="utf-8")).get("signature")
    except (OSError, ValueError):
        return ""
    if staged_sig and staged_sig != current:
        return "the stage predates the pack's current mods"
    return ""


def graph_state(graph_path, pack_root, mods_dir, kube_dirs, export_dir=None, riven_root=None):
    """(state, reasons, graph). state: missing | stale | unknown | fresh."""
    if not graph_path.is_file():
        return "missing", [], None
    graph = load_graph(graph_path)
    inputs = graph.get("inputs")
    if not inputs:
        return "unknown", ["built by an older scanner"], graph
    reasons = []
    if pack_root:
        built = (graph.get("packwiz") or {}).get("signature")
        if built != pwz.mods_signature(pack_root):
            reasons.append("pack mod set changed")
        # jars added by hand to the stage (blocked CurseForge downloads)
        staged = Path((graph.get("packwiz") or {}).get("instance", "")) / "mods"
        if staged.is_dir() and inputs.get("jars") != pg.jar_signature(staged):
            reasons.append("staged jars changed")
    elif riven_root:
        built = (graph.get("riven") or {}).get("signature")
        if built != rvn.mods_signature(riven_root):
            reasons.append("pack mod set changed")
        staged = Path((graph.get("riven") or {}).get("instance", "")) / "mods"
        if staged.is_dir() and inputs.get("jars") != pg.jar_signature(staged):
            reasons.append("staged jars changed")
    elif inputs.get("jars") != pg.jar_signature(mods_dir):
        reasons.append("mod jars changed")
    used = inputs.get("dump_dir")
    if used:
        if inputs.get("dumps") != pg.dump_signature(used):
            reasons.append("recipe dump changed")
    elif any(list((k / "dumps").glob("recipes_*.json")) for k in kube_dirs):
        reasons.append("a KubeJS recipe dump exists but was not used")
    meta = jei.read_meta(export_dir) if export_dir else None
    if meta is not None:
        used = graph.get("jei_export") or {}
        if graph.get("source") != "jei":
            reasons.append("a JEI export exists but the graph was built from the jars")
        elif used.get("jar_signature") != meta.get("jar_signature"):
            reasons.append("the JEI export changed since the graph was built")
    return ("stale" if reasons else "fresh"), reasons, graph

def mtime(paths):
    return max((p.stat().st_mtime for p in paths), default=0)

def cmd_mods(args):
    graph = load_graph(args.graph)
    mods = list((graph.get("mod_metadata") or {}).values())
    if args.modid:
        hit = next((m for m in mods if m.get("id") == args.modid), None)
        if not hit:
            sys.exit("error: no mod %r (try --filter)" % args.modid)
        for key in ("id", "name", "version", "item_count", "recipe_count",
                    "processing_recipe_count", "max_tier", "questline_complexity",
                    "item_namespaces", "recipe_types_top", "depends", "homepage", "packwiz",
                    "description"):
            if hit.get(key) not in (None, "", [], {}):
                print("%s: %s" % (key, hit[key]))
        return
    if args.filter:
        needle = args.filter.lower()
        mods = [m for m in mods if needle in ("%s %s %s" % (
            m.get("id"), m.get("name"), m.get("description"))).lower()]
    elif not args.all:
        mods = [m for m in mods if m.get("content_mod")]
    mods.sort(key=lambda m: (-int(m.get("processing_recipe_count") or 0),
                             -int(m.get("recipe_count") or 0), str(m.get("id"))))
    print("%d mods | id | items/recipes/processing/max tier | complexity | about" % len(mods))
    for m in mods[: args.limit]:
        print("%s | %s/%s/%s/%s | %s | %s" % (
            m.get("id"), m.get("item_count", 0), m.get("recipe_count", 0),
            m.get("processing_recipe_count", 0), m.get("max_tier", "?"),
            m.get("questline_complexity", "?"), short(m.get("description"), 70)))
    more(len(mods), args.limit)

def cmd_find(args):
    graph = load_graph(args.graph)
    names = graph.get("display_names") or {}
    tiers = graph.get("progression_tier") or graph.get("tiers") or {}
    from graph_model import colour_defaults
    keep = colour_defaults(i for ids in (graph.get("items") or {}).values() for i in ids)
    words = [w.lower() for w in args.words]
    phrase = " ".join(words)
    hits = []
    for ns, ids in (graph.get("items") or {}).items():
        if args.mod and ns != args.mod:
            continue
        for iid in ids:
            name = names.get(iid, "").lower()
            path = iid.split(":", 1)[-1].lower()
            if all(w in (iid.lower() if ":" in w else path) or w in name for w in words):
                exact = phrase in (name, iid, iid.split(":")[-1])
                hits.append((not exact, is_junk(iid, keep), tiers.get(iid, 999), iid))
    hits.sort()
    print("%d match(es) | tier | id | name" % len(hits))
    for _exact, junk, tier, iid in hits[: args.limit]:
        print("%s | %s | %s%s" % ("?" if tier == 999 else tier, iid, names.get(iid, ""),
                                  " [junk]" if junk else ""))
    more(len(hits), args.limit)

def _ingredient_has(ing, iid, tags):
    kind = ing["kind"]
    if kind == "item":
        return ing["value"] == iid
    if kind == "any_of":
        return iid in (ing.get("options") or ())
    if kind == "fluid":
        return False
    return ing["value"] in tags

def _ingredient_label(ing):
    kind = ing["kind"]
    if kind == "tag":
        return "#" + ing["value"]
    if kind == "any_of":
        opts = ing.get("options") or []
        return "any of %s%s" % ("/".join(opts[:3]), "..(%d)" % ing["total"] if ing.get("total", 0) > 3 else "")
    return ing["value"] + (" %smB" % ing["amount"] if kind == "fluid" and "amount" in ing else "")

def cmd_item(args):
    graph = load_graph(args.graph)
    iid = args.item_id
    known = any(iid in ids for ids in (graph.get("items") or {}).values())
    tags = {t.split(":", 1)[1] for t, ids in (graph.get("tags") or {}).items()
            if t.startswith("item:") and iid in ids}
    made, used = [], []
    for r in graph.get("recipes") or []:
        if not r.get("conditions_met", 1):
            continue
        if r.get("result_item") == iid:
            made.append(r)
        if any(_ingredient_has(i, iid, tags) for i in r.get("ingredients") or []):
            used.append(r)
    loot = (graph.get("obtainable_from_loot") or {}).get(iid) or []
    world = (graph.get("world_sources") or {}).get(iid) or []
    if not (known or made or used or loot or world):
        sys.exit("error: %s is not in the graph (try `find`)" % iid)
    craft_t = (graph.get("tiers") or {}).get(iid, "?")
    prog_t = (graph.get("progression_tier") or {}).get(iid)
    print("%s | %s | tier %s" % (iid, (graph.get("display_names") or {}).get(iid, "no display name"),
                               craft_t if prog_t is None else "%s (craft depth %s)" % (prog_t, craft_t)))
    g = (graph.get("progression_gate") or {}).get(iid)
    if g:
        why = []
        if g.get("machine"):
            why.append("machine %s (tier %s) for %s" % (g["machine"], g.get("machine_tier"), g.get("category")))
        if g.get("heat"):
            why.append("%s: needs %s (tier %s)" % (g["heat"], g.get("heat_machine"), g.get("heat_tier")))
        if g.get("dimension"):
            why.append("only found in the %s (floor tier %s)" % (g["dimension"], g.get("dimension_floor")))
        if g.get("cycle"):
            why.append("machine/recipe cycle: craft depth used")
        print("progression gate (%s-bound): %s" % (g.get("binding", "?"), "; ".join(why)))
    if iid in (graph.get("machines") or {}):
        print("is a machine for: %s" % ", ".join((graph["machines"][iid])[:8]))
    print("made by %d recipe(s):" % len(made))
    for r in made[: args.limit]:
        parts = Counter(_ingredient_label(i) + (" [catalyst]" if i.get("catalyst") else "")
                        for i in r.get("ingredients") or [])
        machines = r.get("machines") or []
        print("  %s x%s <- %s%s" % (r.get("type"), r.get("result_count", 1),
                                    ", ".join("%dx %s" % (n, v) for v, n in parts.items()) or "?",
                                    " @ %s" % ", ".join(machines[:3]) if machines else ""))
    more(len(made), args.limit)
    outputs = list(dict.fromkeys(r["result_item"] for r in used if r.get("result_item")))
    print("used in %d recipe(s): %s" % (len(used), ", ".join(outputs[: args.limit]) or "-"))
    more(len(outputs), args.limit)
    print("loot sources %d: %s" % (len(loot), ", ".join(loot[: args.limit]) or "-"))
    more(len(loot), args.limit)
    if world:
        print("world sources: %s" % ", ".join(
            "%s%s" % (w["category"], " (%s)" % w["source"] if w.get("source") else "") for w in world[: args.limit]))
    machines = (graph.get("machines") or {}).get(iid)
    if machines:
        print("machine for: %s" % ", ".join(machines[: args.limit]))
