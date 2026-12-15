#!/usr/bin/env python3
"""JEI export source: load a questgen JEI export (format 1) into the Model.

The export is written in game by the questgen_export dev mod (the mcdev skill's `mcdev.sh
export-recipes`): everything JEI shows, so it already includes KubeJS and
datapack changes, dynamic recipes (Tinkers casting, Create sequenced assembly)
and the real item registry. Layout of an export directory:

    meta.json            format, mod list, signature, jar_signature, counts
    categories.json      {categories: [{uid, title, catalysts[], recipe_count, files[]}]}
    recipes/<cat>.<n>.json   {category, recipes: [{index, id?, slots[], fallback?}]}
    registries/items.N.json  {items: [{id, name, mod, tags[], creative_tabs[]}]}
    registries/fluids.N.json {fluids: [{id, name, mod, source, tags[]}]}
    registries/loot.N.json   {loot: [{id, type?, items[], tags[], tables[]}]}
    errors.json

A slot is {role INPUT|OUTPUT|CATALYST|RENDER_ONLY, name?, tag?{registry,id},
alternatives[{type item_stack|fluid_stack|other, id, count|amount, ...}],
alternatives_total?}. Every chunk is streamed one file at a time; display-only
categories (tag member lists, anvil, fuel ...) are never parsed.
"""

import hashlib
import json
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import graph_model as gm  # noqa: E402

SUPPORTED_FORMAT = 1
JAR_SIGNATURE_IGNORED = ("mcmcp", "spark", "questgen-export")
# world categories whose outputs exist in the world from the start (tier 0)
WORLD_SEED_CATEGORIES = {"jeresources:worldgen", "jei_ores:ore", "jei_ores:geode"}
MACHINE_SLOTS = 6  # category machines copied onto each recipe (full list: categories[])
MAX_OUTPUTS_PER_SLOT = 64
MAX_BIOMES = 8


# ---------------------------------------------------------------- export meta


def export_jar_signature(mods_dir) -> str:
    """sha256 of sorted `filename:size` of the top-level jars, ignoring the dev
    helper mods (mcmcp*, spark*, questgen-export*). Same definition as the
    exporter's meta.jar_signature."""
    jars = sorted(
        p
        for p in Path(mods_dir).glob("*.jar")
        if p.is_file() and not p.name.lower().startswith(JAR_SIGNATURE_IGNORED)
    )
    text = "\n".join("%s:%d" % (p.name, p.stat().st_size) for p in jars)
    return hashlib.sha256(text.encode()).hexdigest()


def read_meta(export_dir):
    """meta.json dict, or None when the directory is not a finished export."""
    export_dir = Path(export_dir)
    try:
        meta = json.loads((export_dir / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict) or not (export_dir / "categories.json").is_file():
        return None
    return meta


def freshness(export_dir, mods_dir=None) -> dict:
    """{state: FRESH|STALE|MISSING, path, signature, jar_signature, counts, reason}.

    FRESH when the export's jar_signature equals the one computed from
    `mods_dir` (STALE otherwise; FRESH-unverified when no mods dir is known)."""
    meta = read_meta(export_dir) if export_dir else None
    if meta is None:
        return {"state": "MISSING", "path": str(export_dir) if export_dir else None}
    info = {
        "path": str(export_dir),
        "signature": meta.get("signature"),
        "jar_signature": meta.get("jar_signature"),
        "counts": meta.get("counts") or {},
        "format": meta.get("format"),
    }
    if meta.get("format") != SUPPORTED_FORMAT:
        info.update(state="STALE", reason="export format %r is not supported (need %d)" % (meta.get("format"), SUPPORTED_FORMAT))
        return info
    if mods_dir is None or not Path(mods_dir).is_dir():
        info.update(state="FRESH", reason="mods dir unknown, not verified")
        return info
    current = export_jar_signature(mods_dir)
    info["current_jar_signature"] = current
    if current == meta.get("jar_signature"):
        info["state"] = "FRESH"
    else:
        info.update(state="STALE", reason="mod jars changed since the export")
    return info


# ---------------------------------------------------------------- slot helpers


def _alts(slot):
    """Distinct (kind, node id, quantity) alternatives; item_stack/fluid_stack only.
    Alternatives that differ only by data components collapse to one id."""
    seen = set()
    out = []
    for a in slot.get("alternatives") or ():
        t = a.get("type")
        if t == "item_stack":
            kind, nid, q = "item", a.get("id"), a.get("count", 1)
        elif t == "fluid_stack":
            kind, nid, q = "fluid", "fluid:" + str(a.get("id")), a.get("amount", 0)
        else:
            continue
        if not nid or nid in seen:
            continue
        seen.add(nid)
        out.append((kind, nid, q))
    return out


def _ingredient(slot, alts, catalyst, item_tags):
    tag = slot.get("tag")
    tag_registry = (tag or {}).get("registry", "")
    if tag and tag_registry.endswith("item") and all(k == "item" for k, _, _ in alts):
        tid = tag["id"]
        if tid not in item_tags:  # tag unknown to the registry dump: use the shown members
            item_tags[tid] = {v for _, v, _ in alts}
        ing = {"kind": "tag", "value": tid, "count": alts[0][2]}
    elif len(alts) == 1:
        kind, nid, q = alts[0]
        ing = {"kind": kind, "value": nid}
        ing["count" if kind == "item" else "amount"] = q
    else:
        opts = [v for _, v, _ in alts[: gm.ANY_OF_CAP]]
        total = max(len(alts), slot.get("alternatives_total") or 0)
        label = ("#" + tag["id"]) if tag else "any_of:%s+%d" % (opts[0], len(alts) - 1)
        ing = {"kind": "any_of", "value": label, "options": opts, "total": total}
    if catalyst:
        ing["catalyst"] = True
    if slot.get("name"):
        ing["slot"] = slot["name"]
    return ing


def _compact(role, ing):
    """Compact slot row: [role I|C, kind, value|options[:4], qty|total]."""
    if ing["kind"] == "any_of":
        return [role, "any_of", ing["options"][:4], ing["total"]]
    return [role, ing["kind"], ing["value"], ing.get("count", ing.get("amount", 1))]


def _output_nodes(slot, alts):
    outs = []
    for kind, nid, q in alts[:MAX_OUTPUTS_PER_SLOT]:
        o = {"kind": kind, "value": nid}
        o["count" if kind == "item" else "amount"] = q
        outs.append(o)
    return outs


# ---------------------------------------------------------------- loader


def _chunks(export_dir, prefix, key):
    for p in sorted((Path(export_dir) / "registries").glob(prefix + ".*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        yield from data.get(key) or ()


def _loot_category(entry):
    t = entry.get("type")
    if t:
        return t.split(":", 1)[-1]
    path = entry["id"].split(":", 1)[-1]
    for prefix, name in (("chests/", "chest"), ("entities/", "entity"), ("blocks/", "block"), ("block/", "block")):
        if path.startswith(prefix):
            return name
    return "other"


def _self_drop(entry, item):
    """True when a block loot table drops the block itself (`ns:blocks/x` -> `ns:x`)."""
    if entry.get("type") != "minecraft:block" and "blocks/" not in entry["id"] and "block/" not in entry["id"]:
        return False
    ns, _, path = entry["id"].partition(":")
    return item == "%s:%s" % (ns, path.rsplit("/", 1)[-1])


def _load_loot(export_dir, item_tags, model):
    tables = {}
    for p in sorted((Path(export_dir) / "registries").glob("loot.*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for e in data.get("loot") or ():
            tables[e["id"]] = e
    graph_loot = []
    for tid, e in tables.items():
        drops = []
        for it in e.get("items") or ():
            d = {"item": it}
            if _self_drop(e, it):
                d["self_drop"] = True
            drops.append(d)
        for tg in e.get("tags") or ():
            drops.append({"item": "#" + tg})
        graph_loot.append(
            {
                "id": tid,
                "category": _loot_category(e),
                "mod": tid.split(":", 1)[0],
                "drops": drops,
                "tables": list(e.get("tables") or ()),
            }
        )
    model.loot = graph_loot

    # effective item set per table: own items (minus block self drops), tag
    # members and nested tables, cycle-safe
    memo = {}

    def effective(tid, stack):
        if tid in memo:
            return memo[tid]
        e = tables.get(tid)
        if e is None or tid in stack:
            return set()
        stack = stack | {tid}
        out = {it for it in e.get("items") or () if not _self_drop(e, it)}
        for tg in e.get("tags") or ():
            out.update(item_tags.get(tg, ()))
        for sub in e.get("tables") or ():
            out.update(effective(sub, stack))
        memo[tid] = out
        return out

    obtainable = defaultdict(list)
    for tid in tables:
        for it in effective(tid, frozenset()):
            obtainable[it].append(tid)
    model.obtainable_from_loot = {k: sorted(v) for k, v in obtainable.items()}
    return len(tables)


def load_model(export_dir, jar_tags_out=None, jar_item_tags=None):
    """Load a JEI export into a `graph_model.Model` (source "jei").

    `jar_tags_out` / `jar_item_tags` are the jar scan's tags: any tag the export
    does not carry is filled from there (fallback)."""
    export_dir = Path(export_dir)
    meta = read_meta(export_dir)
    if meta is None:
        raise ValueError("%s is not a questgen JEI export (no meta.json / categories.json)" % export_dir)
    if meta.get("format") != SUPPORTED_FORMAT:
        raise ValueError("unsupported export format %r (expected %d)" % (meta.get("format"), SUPPORTED_FORMAT))
    categories_raw = json.loads((export_dir / "categories.json").read_text(encoding="utf-8"))["categories"]

    model = gm.Model(source="jei", ownership="namespace")

    # ---- registries: items, fluids, tags
    items = defaultdict(list)
    item_tags = defaultdict(set)
    names = {}
    hidden = []
    for e in _chunks(export_dir, "items", "items"):
        iid = e["id"]
        items[iid.split(":", 1)[0]].append(iid)
        if e.get("name"):
            names[iid] = e["name"]
        if not e.get("creative_tabs"):
            hidden.append(iid)
        for t in e.get("tags") or ():
            item_tags[t].add(iid)
    fluid_tags = defaultdict(set)
    fluids = {}
    for e in _chunks(export_dir, "fluids", "fluids"):
        if not e.get("source", True):
            continue  # flowing variants are not nodes
        node = "fluid:" + e["id"]
        fluids[node] = {"name": e.get("name") or "", "mod": e.get("mod") or e["id"].split(":", 1)[0]}
        if e.get("name"):
            names[node] = e["name"]
        for t in e.get("tags") or ():
            fluid_tags[t].add(node)
    # fallback: tags the registry dump does not know
    for tid, members in (jar_item_tags or {}).items():
        item_tags.setdefault(tid, set(members))
    model.items = {ns: sorted(ids) for ns, ids in items.items()}
    model.display_names = names
    model.fluids = fluids
    model.hidden_items = sorted(hidden)

    # ---- categories
    categories = {}
    machine_map = defaultdict(set)
    for c in categories_raw:
        uid = c["uid"]
        kind, known = gm.classify_category(uid)
        seen = []
        for a in c.get("catalysts") or ():
            nid = a.get("id")
            if nid and a.get("type") == "item_stack" and nid not in seen:
                seen.append(nid)
        entry = {
            "title": c.get("title") or uid,
            "kind": kind,
            "known": known,
            "recipe_count": c.get("recipe_count", 0),
            "machines_total": len(seen),
            "machines": seen[: gm.MAX_CATEGORY_MACHINES],
        }
        dup = gm.CATEGORY_DUPLICATE_OF.get(uid)
        if dup:
            entry["duplicate_of"] = dup
        categories[uid] = entry
        if kind == "production" and len(seen) <= gm.MAX_CATEGORY_MACHINES:
            for m in seen:
                machine_map[m].add(uid)
    model.categories = categories

    # ---- loot
    loot_tables = _load_loot(export_dir, item_tags, model)

    # ---- recipes
    recipes = []
    base_index = {}  # signature -> recipe (non-duplicate production categories)
    cov = {
        "recipes_by_category": Counter(),
        "recipes_skipped_no_output": Counter(),
        "recipes_failed": 0,
        "recipes_fallback": 0,
        "any_of_capped": 0,
        "merged_duplicates": Counter(),
    }
    world_sources = defaultdict(list)
    seeds = set()
    info = {"texts": False, "items": []}

    ordered = sorted(categories_raw, key=lambda c: c["uid"] in gm.CATEGORY_DUPLICATE_OF)
    for c in ordered:
        uid = c["uid"]
        cat = categories[uid]
        kind = cat["kind"]
        files = c.get("files") or []
        if kind == "display":
            if uid == "jei:information":
                for rel in files:
                    for r in _recipes_in(export_dir, rel):
                        for s in r["slots"]:
                            info["items"].extend(v for k, v, _ in _alts(s) if k == "item")
            continue
        if kind == "world":
            _load_world(export_dir, uid, files, world_sources, seeds)
            continue
        dup_of = cat.get("duplicate_of")
        cat_machines = cat["machines"] if cat["machines_total"] <= gm.MAX_CATEGORY_MACHINES else []
        local = []
        render = Counter()
        for rel in files:
            for r in _recipes_in(export_dir, rel):
                if r.get("failed"):
                    cov["recipes_failed"] += 1
                    continue
                rec, ro = _convert(uid, r, item_tags, cat_machines, cov)
                if rec is None:
                    cov["recipes_skipped_no_output"][uid] += 1
                    continue
                if r.get("fallback"):
                    cov["recipes_fallback"] += 1
                    rec["fallback"] = True
                for rid in ro:
                    render[rid] += 1
                local.append((rec, ro))
        # RENDER_ONLY single items that repeat in a category (blaze burner) are machines
        hot = {rid for rid, n in render.items() if n >= 3 or "burner" in rid}
        for rec, ro in local:
            extra = [rid for rid in ro if rid in hot]
            if extra:
                rec["extra_machines"] = extra
                rec["machines"] = rec["machines"] + [m for m in extra if m not in rec["machines"]]
                for m in extra:
                    machine_map[m].add(uid)
            sig = _signature(rec)
            if dup_of:
                base = base_index.get(sig)
                if base is not None:
                    base.setdefault("also_via", [])
                    if uid not in base["also_via"]:
                        base["also_via"].append(uid)
                    cov["merged_duplicates"][uid] += 1
                    continue
            else:
                base_index.setdefault(sig, rec)
            recipes.append(rec)
            cov["recipes_by_category"][uid] += 1
    model.recipes = recipes
    model.world_sources = {k: v for k, v in world_sources.items()}
    model.seeds = seeds
    model.machines = {m: sorted(cs) for m, cs in machine_map.items()}
    info["items"] = sorted(set(info["items"]))
    model.info = info

    # ---- tags (graph "tags": registry:id -> members); jar tags fill the rest
    tags_out = dict(jar_tags_out or {})
    for tid, members in item_tags.items():
        tags_out["item:" + tid] = sorted(members)
    for tid, members in fluid_tags.items():
        tags_out["fluid:" + tid] = sorted(members)
    model.tags_out = tags_out
    model.item_tags = dict(item_tags)

    # ---- coverage
    unclassified = sorted(uid for uid, c in categories.items() if not c["known"])
    null_result = sum(cov["recipes_skipped_no_output"].values())
    model.coverage = {
        "recipes_total": len(recipes),
        "recipes_by_source": {"jei": len(recipes)},
        "null_result": null_result,
        "null_result_types": dict(cov["recipes_skipped_no_output"].most_common(15)),
        "bad_json_files": 0,
        "tags_resolved": len(item_tags),
        "unresolved_tags": [],
        "loot_tables": loot_tables,
        "categories_total": len(categories),
        "categories_by_kind": dict(Counter(c["kind"] for c in categories.values())),
        "unclassified_categories": unclassified,
        "recipes_by_category": dict(cov["recipes_by_category"].most_common()),
        "display_recipes_skipped": sum(c["recipe_count"] for c in categories.values() if c["kind"] == "display"),
        "world_categories": sorted(uid for uid, c in categories.items() if c["kind"] == "world"),
        "merged_duplicate_recipes": dict(cov["merged_duplicates"]),
        "recipes_failed": cov["recipes_failed"],
        "recipes_fallback": cov["recipes_fallback"],
        "any_of_capped": cov["any_of_capped"],
        "export_errors": meta.get("errors", 0),
        "export_counts": meta.get("counts") or {},
    }
    return model


def _recipes_in(export_dir, rel):
    try:
        data = json.loads((Path(export_dir) / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data.get("recipes") or []


def _signature(rec):
    outs = tuple(sorted(o["value"] for o in rec["outputs"]))
    ins = tuple(sorted({"%s:%s" % (i["kind"], i["value"]) for i in rec["ingredients"]}))
    return outs, ins


def _convert(uid, r, item_tags, cat_machines, cov):
    """JEI recipe -> graph recipe dict, or (None, ()) when it has no output.
    Second value: RENDER_ONLY single-item ids (machine candidates)."""
    ingredients = []
    outputs = []
    slots = []
    render_only = []
    seen_out = set()
    in_ids = set()
    for s in r.get("slots") or ():
        role = s.get("role")
        alts = _alts(s)
        if not alts:
            continue
        if role in ("INPUT", "CATALYST"):
            ing = _ingredient(s, alts, role == "CATALYST", item_tags)
            if ing["kind"] == "any_of":
                if ing["total"] > len(ing["options"]):
                    cov["any_of_capped"] += 1
            ingredients.append(ing)
            slots.append(_compact("C" if role == "CATALYST" else "I", ing))
            in_ids.update(v for _, v, _ in alts)
        elif role == "OUTPUT":
            for o in _output_nodes(s, alts):
                if o["value"] not in seen_out:
                    seen_out.add(o["value"])
                    outputs.append(o)
            first = alts[0]
            slots.append(["O", first[0], first[1] if len(alts) == 1 else [v for _, v, _ in alts[:4]], first[2]])
        elif role == "RENDER_ONLY":
            if len(alts) == 1 and alts[0][0] == "item":
                render_only.append(alts[0][1])
    if not outputs:
        return None, ()
    primary = next((o for o in outputs if o["kind"] == "item"), outputs[0])
    rid = r.get("id") or "%s#%d" % (uid, r.get("index", 0))
    mod = rid.split(":", 1)[0] if ":" in rid else uid.split(":", 1)[0]
    rec = {
        "id": rid,
        "type": uid,
        "mod": mod,
        "result_item": primary["value"],
        "result_count": primary.get("count", primary.get("amount", 1)),
        "ingredients": ingredients,
        "source": "jei",
        "conditions_met": 1,
        "category": uid,
        "outputs": outputs,
        "machines": cat_machines[:MACHINE_SLOTS],
        "slots": slots,
    }
    fin = [{"id": i["value"], "amount": i["amount"]} for i in ingredients if i["kind"] == "fluid"]
    fout = [{"id": o["value"], "amount": o["amount"]} for o in outputs if o["kind"] == "fluid"]
    if fin:
        rec["fluids_in"] = fin
    if fout:
        rec["fluids_out"] = fout
    if not r.get("id"):
        rec["synthetic_id"] = True
    ro = [x for x in dict.fromkeys(render_only) if x not in in_ids and x not in seen_out]
    return rec, ro


def _load_world(export_dir, uid, files, world_sources, seeds):
    """JER / JEI Ores pages -> world_sources[item] = [{category, ...}]."""
    for rel in files:
        for r in _recipes_in(export_dir, rel):
            source = None
            biomes = []
            outs = []
            for s in r.get("slots") or ():
                role = s.get("role")
                if role == "OUTPUT":
                    for k, v, _ in _alts(s):
                        if k == "item":
                            outs.append(v)
                elif role == "CATALYST":
                    for a in s.get("alternatives") or ():
                        if a.get("type") == "item_stack" and source is None:
                            source = a.get("id")
                        elif a.get("type") not in ("item_stack", "fluid_stack") and a.get("id") and len(biomes) < MAX_BIOMES:
                            if a["id"] not in biomes:
                                biomes.append(a["id"])
            for it in dict.fromkeys(outs):
                entry = {"category": uid}
                if source and uid == "jeresources:mob":
                    entry["source"] = source
                if biomes:
                    entry["biomes"] = list(biomes)
                lst = world_sources[it]
                if entry not in lst and len(lst) < 12:
                    lst.append(entry)
                if uid in WORLD_SEED_CATEGORIES:
                    seeds.add(it)
