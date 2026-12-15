#!/usr/bin/env python3
"""Offline jar scanner: the original pack_graph source, now one of two sources.

`load()` reads recipes, tags, loot, lang names and mod metadata straight out of
the mod jars and returns the source-neutral `graph_model.Model`. It is the
fallback when no JEI export exists (or with --offline) and always supplies mod
metadata, the Questlog schema and the tag fallback. Data layers, lowest first:
vanilla client jar, NeoForge universal jar (Prism libraries or --vanilla-jar /
--neoforge-jar; skipped when missing), mod jars in dependency load order, global
datapack folders a loader mod reads, kubejs/data. The highest layer wins a
recipe/loot id, tags merge unless "replace"; recipes with failing
neoforge:conditions are dropped. It cannot see KubeJS script changes or dynamic
recipes (Tinkers, Create sequenced assembly parts ...), which is why its graphs
are marked `partial`.

This is a vendored fork of mckg-build (https://github.com/Goldferret/mckg-build,
MIT license, commit 9f8dfef6d38e13ed4116d804a4bbf1227c6af34f); see
THIRD_PARTY_LICENSES.md at the skill root.
"""

import hashlib
import json
import re
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import zipfile
from collections import defaultdict, Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import graph_model as gm  # noqa: E402


# ===========================================================================
# Vendored from mckg-build @ 9f8dfef — src/mkgraph/jar_utils.py (MIT)
# ===========================================================================

RECIPE_DIRS = {"recipe", "recipes"}
TAG_DIRS = {"tags"}
LOOT_DIRS = {"loot_table", "loot_tables"}

# [pack_graph] upstream silently swallowed JSON errors; count them instead.
BAD_JSON = [0]

# [pack_graph] `jar` may be a Path OR a (label, ZipFile) handle for nested jars.


@contextmanager
def _zip_of(jar):
    if isinstance(jar, tuple):
        yield jar[1]
    else:
        with zipfile.ZipFile(jar) as z:
            yield z


def _iter_dir_files(root: Path, subdirs: set):
    """Directory twin of the zip walk: yield (modid, 'data/<ns>/<sub>/<rel>', data)
    for <root>/data/<ns>/<sub>/**.json. [pack_graph]"""
    data_root = root / "data"
    if not data_root.is_dir():
        return
    for ns_dir in sorted(p for p in data_root.iterdir() if p.is_dir()):
        for sub in sorted(subdirs):
            sub_dir = ns_dir / sub
            if not sub_dir.is_dir():
                continue
            for f in sorted(sub_dir.rglob("*.json")):
                rel = "data/%s/%s/%s" % (ns_dir.name, sub, f.relative_to(sub_dir).as_posix())
                try:
                    yield ns_dir.name, rel, json.loads(f.read_text("utf-8", errors="replace"))
                except (json.JSONDecodeError, OSError):
                    BAD_JSON[0] += 1


def iter_data_files(jar, subdirs: set) -> Iterator[tuple[str, str, dict]]:
    """Yield (modid, relative_path, parsed_json) for every JSON file inside
    data/<modid>/<subdir>/... in the given JAR, nested-JAR handle or directory."""
    if isinstance(jar, Path) and jar.is_dir():
        yield from _iter_dir_files(jar, subdirs)
        return
    try:
        with _zip_of(jar) as z:
            for name in z.namelist():
                parts = name.split("/")
                if len(parts) < 4:
                    continue
                if parts[0] != "data":
                    continue
                modid = parts[1]
                subdir = parts[2]
                if subdir not in subdirs:
                    continue
                if not name.endswith(".json"):
                    continue
                try:
                    raw = z.read(name).decode("utf-8", errors="replace")
                    data = json.loads(raw)
                    yield modid, name, data
                except (json.JSONDecodeError, UnicodeDecodeError):
                    BAD_JSON[0] += 1
                    continue
    except zipfile.BadZipFile:
        pass


def read_modids(jar) -> list[str]:
    """Mod IDs declared in this JAR (multi-mod JARs yield several)."""
    ids = []
    try:
        with _zip_of(jar) as z:
            names_set = set(z.namelist())
            for toml_path in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if toml_path in names_set:
                    raw = z.read(toml_path).decode("utf-8", errors="replace")
                    for m in re.finditer(r'modId\s*=\s*["\']([^"\']+)["\']', raw):
                        mid = m.group(1)
                        if mid not in ("examplemod",):
                            ids.append(mid)
                    if ids:
                        return list(dict.fromkeys(ids))
            for name in z.namelist():
                parts = name.split("/")
                if parts[0] == "data" and len(parts) >= 3:
                    ids.append(parts[1])
    except zipfile.BadZipFile:
        pass
    return list(dict.fromkeys(ids))


def build_installed_modids(jars) -> set:
    """All mod IDs present, including nested jarjar modules. [pack_graph]"""
    ids = set()
    for jar in jars:
        for mid in read_modids(jar):
            ids.add(mid)
    return ids


class CondCtx:
    """What `neoforge:conditions` are evaluated against: the installed mod ids,
    the resolved item tags and the item ids known to exist. [pack_graph]"""

    BUILTIN = ("minecraft", "neoforge", "c")

    def __init__(self, installed, item_tags=None, known_items=None, base_loaded=False):
        self.installed = set(installed) | {"minecraft", "neoforge"}
        self.item_tags = item_tags or {}
        self.known_items = known_items or set()
        self.base_loaded = base_loaded  # vanilla/NeoForge data layers present
        self.unknown = Counter()  # condition type -> times it could not be decided
        self.notes = Counter()  # ingredient shapes that were approximated


def _norm_ctype(t) -> str:
    t = str(t or "")
    return "neoforge:" + t[len("forge:"):] if t.startswith("forge:") else t


def _item_exists(item, ctx):
    """True / False / None (not determinable) for an item id."""
    if not isinstance(item, str) or ":" not in item:
        return False
    ns = item.split(":", 1)[0]
    if ns not in ctx.installed and ns not in CondCtx.BUILTIN:
        return False
    if item in ctx.known_items:
        return True
    if ns in CondCtx.BUILTIN and not ctx.base_loaded:
        return None
    return None


def _tri_all(vals):
    if any(v is False for v in vals):
        return False
    return None if any(v is None for v in vals) else True


def _tri_any(vals):
    if any(v is True for v in vals):
        return True
    return None if any(v is None for v in vals) else False


def eval_condition(cond, ctx):
    """One NeoForge (or legacy forge:) condition -> True / False / None (unknown)."""
    if not isinstance(cond, dict):
        ctx.unknown["<malformed>"] += 1
        return None
    ctype = _norm_ctype(cond.get("type"))
    if ctype in ("neoforge:true", "neoforge:always"):
        return True
    if ctype in ("neoforge:false", "neoforge:never"):
        return False
    if ctype == "neoforge:mod_loaded":
        return cond.get("modid", "") in ctx.installed
    if ctype == "neoforge:not":
        v = eval_condition(cond.get("value"), ctx)
        return None if v is None else not v
    if ctype in ("neoforge:and", "neoforge:or"):
        vals = [eval_condition(c, ctx) for c in cond.get("values") or []]
        return _tri_all(vals) if ctype == "neoforge:and" else _tri_any(vals)
    if ctype == "neoforge:item_exists":
        return _item_exists(cond.get("item"), ctx)
    if ctype == "neoforge:tag_empty":
        tag = cond.get("tag")
        members = ctx.item_tags.get(tag)
        if members is None:
            ns = str(tag).split(":", 1)[0]
            return None if (ns in CondCtx.BUILTIN and not ctx.base_loaded) else True
        live = [m for m in members if not m.startswith("#") and _item_exists(m, ctx) is not False]
        return not live
    ctx.unknown[ctype or "<untyped>"] += 1
    return None


def check_conditions(data, ctx) -> object:
    """Recipe/loot-level conditions -> True / False / None. `neoforge:conditions`
    (and the legacy top-level `conditions` array of forge:* types); all must hold."""
    if not isinstance(data, dict):
        return True
    conds = data.get("neoforge:conditions")
    if conds is None:
        legacy = data.get("conditions")
        if (
            isinstance(legacy, list)
            and legacy
            and all(isinstance(c, dict) and str(c.get("type", "")).startswith(("forge:", "neoforge:")) for c in legacy)
        ):
            conds = legacy
    if not conds:
        return True
    if isinstance(conds, dict):
        conds = [conds]
    return _tri_all([eval_condition(c, ctx) for c in conds])


def evaluate_conditions(data: dict, installed: set) -> int:
    """Back-compat wrapper: 1 pass, 0 fail, 2 unknown."""
    r = check_conditions(data, CondCtx(installed))
    return 2 if r is None else int(bool(r))


# ===========================================================================
# Vendored from mckg-build @ 9f8dfef — src/mkgraph/extract_tags.py (MIT)
# ===========================================================================


@dataclass
class RawTag:
    registry: str
    namespace: str
    name: str
    replace: bool
    values: list
    source: str


_REGISTRY_NORM = {
    "items": "item",
    "blocks": "block",
    "fluids": "fluid",
    "entity_types": "entity_type",
    "functions": "function",
    "game_events": "game_event",
}


def _tag_values(vals) -> list:
    """Tag entries: plain strings or {"id": ..., "required": ...} objects."""
    out = []
    for v in vals or []:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict) and isinstance(v.get("id"), str):
            out.append(v["id"])
    return out


def _iter_tag_files(handle, source_label: str):
    for modid, path, data in iter_data_files(handle, TAG_DIRS):
        parts = path.split("/")
        if len(parts) < 5:
            continue
        # [pack_graph] tolerate bare-array tag files (nonstandard but seen in the wild)
        if isinstance(data, list):
            data = {"values": data}
        elif not isinstance(data, dict):
            continue
        registry = _REGISTRY_NORM.get(parts[3], parts[3])
        name = "/".join(parts[4:]).replace(".json", "")
        yield RawTag(
            registry=registry,
            namespace=modid,
            name=name,
            replace=bool(data.get("replace", False)),
            values=_tag_values(data.get("values")),
            source=source_label,
        )


def extract_tags(jars, vanilla_dir=None):
    """Raw tag files in load order (lowest layer first). `jars` are handles or Layers."""
    tags = []
    for layer in _as_layers(jars, vanilla_dir):
        tags.extend(_iter_tag_files(layer.handle, layer.label))
    return tags


def resolve_tags(raw_tags, report=None):
    """Merge tag files in order: later files append, `"replace": true` discards
    what lower layers contributed. `report` collects the replacements."""
    merged = {}
    for rt in raw_tags:
        key = (rt.registry, "%s:%s" % (rt.namespace, rt.name))
        if rt.replace or key not in merged:
            if rt.replace and key in merged and report is not None:
                report.append({"tag": key[1], "registry": key[0], "by": rt.source})
            merged[key] = list(rt.values)
        else:
            merged[key].extend(rt.values)
    return {k: set(v) for k, v in merged.items()}


def resolve_nested(resolved, max_depth: int = 10):
    for _ in range(max_depth):
        changed = False
        for key, values in resolved.items():
            registry = key[0]
            new_values = set()
            for v in values:
                if v.startswith("#"):
                    ref_key = (registry, v[1:])
                    if ref_key in resolved:
                        new_values.update(resolved[ref_key])
                        changed = True
                    else:
                        new_values.add(v)
                else:
                    new_values.add(v)
            resolved[key] = new_values
        if not changed:
            break
    return resolved


# ===========================================================================
# Vendored from mckg-build @ 9f8dfef — src/mkgraph/extract_recipes.py (MIT)
# ===========================================================================


def _first_item_entry(lst, count_key: str = "count"):
    item_entries = [
        r for r in lst if isinstance(r, dict) and ("item" in r or "id" in r)
    ]
    primary = next(
        (r for r in item_entries if r.get("chance", 1.0) >= 1.0),
        item_entries[0] if item_entries else None,
    )
    if primary is not None:
        item = primary.get("item") or primary.get("id")
        if not isinstance(item, str):
            return None, 1
        raw_count = primary.get(count_key, primary.get("count", 1))
        if not isinstance(raw_count, int):
            try:
                raw_count = int(raw_count)
            except (TypeError, ValueError):
                raw_count = 1
        return item, raw_count
    fluid_entries = [r for r in lst if isinstance(r, dict) and "fluid" in r]
    if fluid_entries:
        fluid_id = fluid_entries[0].get("fluid")
        if isinstance(fluid_id, str):
            raw_count = fluid_entries[0].get(
                "amount", fluid_entries[0].get(count_key, 1)
            )
            if not isinstance(raw_count, int):
                try:
                    raw_count = int(raw_count)
                except (TypeError, ValueError):
                    raw_count = 1
            return "fluid:%s" % fluid_id, raw_count
    return None, 1





def _unwrap_conditional(data: dict, ctx):
    """forge:/neoforge: conditional wrapper: the first entry whose conditions hold."""
    for entry in data.get("recipes", []):
        if not isinstance(entry, dict):
            continue
        if check_conditions({"conditions": entry.get("conditions", [])}, ctx) is not False:
            return entry.get("recipe")
    return None


def _get_result(data: dict):
    res = data.get("result")
    if res is not None:
        if isinstance(res, str):
            return res, 1
        if isinstance(res, dict):
            item = res.get("item") or res.get("id")
            if isinstance(item, str):
                count = res.get("count", 1)
                if not isinstance(count, int):
                    try:
                        count = int(count)
                    except (TypeError, ValueError):
                        count = 1
                return item, count
            tag = res.get("tag")
            if isinstance(tag, str):
                return "tag:%s" % tag, 1
            fluid = res.get("fluid")
            if isinstance(fluid, str):
                count = res.get("amount", res.get("count", 1))
                if not isinstance(count, int):
                    try:
                        count = int(count)
                    except (TypeError, ValueError):
                        count = 1
                return "fluid:%s" % fluid, count
            return None, 1
        if isinstance(res, list):
            return _first_item_entry(res)

    results = data.get("results")
    if isinstance(results, list):
        return _first_item_entry(results)

    item_outputs = data.get("item_outputs")
    if isinstance(item_outputs, list):
        return _first_item_entry(item_outputs, count_key="amount")

    output = data.get("output")
    if isinstance(output, dict):
        item = output.get("item") or output.get("id")
        if isinstance(item, str):
            count = output.get("count", output.get("amount", 1))
            if not isinstance(count, int):
                try:
                    count = int(count)
                except (TypeError, ValueError):
                    count = 1
            return item, count
        fluid = output.get("fluid")
        if isinstance(fluid, str):
            count = output.get("amount", output.get("count", 1))
            if not isinstance(count, int):
                try:
                    count = int(count)
                except (TypeError, ValueError):
                    count = 1
            return "fluid:%s" % fluid, count
    return None, 1


def _leaves(obj, notes, out, count=None):
    """Flatten one ingredient JSON value into (kind, value, count) leaves.

    Handles plain ids / '#tags', {item|id|tag|fluid|items}, arrays (alternatives)
    and the NeoForge ingredient types: compound (any_of), difference (its base
    only) and intersection (its first child only); both approximations are
    counted in `notes`."""
    if obj is None:
        return
    if isinstance(obj, str):
        if obj.startswith("#"):
            out.append(("tag", obj[1:], count))
        elif obj:
            out.append(("item", obj, count))
    elif isinstance(obj, list):
        for x in obj:
            _leaves(x, notes, out, count)
    elif isinstance(obj, dict):
        t = _norm_ctype(obj.get("type"))
        c = obj.get("count", count)
        if not isinstance(c, int):
            c = count
        if t == "neoforge:difference":
            notes["difference_base_only"] += 1
            _leaves(obj.get("base"), notes, out, c)
        elif t == "neoforge:intersection":
            notes["intersection_first_child"] += 1
            kids = obj.get("children") or obj.get("ingredients") or []
            _leaves(kids[:1] if isinstance(kids, list) else kids, notes, out, c)
        elif t == "neoforge:compound" or (
            isinstance(obj.get("ingredients"), (list, dict)) and not any(k in obj for k in ("item", "id", "tag", "fluid"))
        ):
            notes["compound"] += 1
            _leaves(obj.get("ingredients"), notes, out, c)
        elif "item" in obj:
            _leaves(obj["item"], notes, out, c)
        elif "id" in obj:
            _leaves(obj["id"], notes, out, c)
        elif "items" in obj:
            _leaves(obj["items"], notes, out, c)
        elif "tag" in obj:
            if isinstance(obj["tag"], str):
                out.append(("tag", obj["tag"].lstrip("#"), c))
        elif isinstance(obj.get("fluid"), str):
            out.append(("fluid", "fluid:" + obj["fluid"], obj.get("amount", c)))


def _ingredient_of(leaves):
    """One recipe slot (alternatives are OR) -> ingredient dict or None."""
    seen = {}
    for kind, value, count in leaves:
        seen.setdefault((kind, value), count)
    if not seen:
        return None
    if len(seen) == 1:
        (kind, value), count = next(iter(seen.items()))
        ing = {"kind": kind, "value": value}
        if isinstance(count, int) and count > 1:
            ing["amount" if kind == "fluid" else "count"] = count
        return ing
    opts = [("#" + v) if k == "tag" else v for (k, v) in seen]
    return {"kind": "any_of", "value": "any_of:%s+%d" % (opts[0], len(opts) - 1), "options": opts, "total": len(opts)}


def _expand_any_of(ing, item_tags):
    """Replace '#tag' options of an any_of slot by the tag's members."""
    if ing.get("kind") != "any_of":
        return ing
    flat = []
    for o in ing["options"]:
        if o.startswith("#"):
            flat.extend(sorted(m for m in item_tags.get(o[1:], ()) if not m.startswith("#")))
        else:
            flat.append(o)
    flat = list(dict.fromkeys(flat))
    ing["total"] = len(flat)
    ing["options"] = flat[: gm.ANY_OF_CAP]
    return ing


SLOT_FIELDS = ("ingredient", "template", "base", "addition", "fluid_ingredient", "fluid_ingredients")


def _extract_ingredients(data: dict, notes=None, item_tags=None) -> list:
    """Ingredient slots of any recipe JSON: `key` whenever present (shaped and
    custom types alike), `ingredients` (each element a slot, an array element
    being OR alternatives) and the single-slot fields."""
    notes = notes if notes is not None else Counter()
    slots = []
    key = data.get("key")
    if isinstance(key, dict):
        slots.extend(key.values())
    ing = data.get("ingredients")
    if isinstance(ing, list):
        slots.extend(ing)
    elif ing is not None:
        slots.append(ing)
    for f in SLOT_FIELDS:
        if f in data:
            v = data[f]
            if f.endswith("s") and isinstance(v, list):
                slots.extend(v)
            else:
                slots.append(v)
    pairs = []
    seen = set()
    for slot in slots:
        leaves = []
        _leaves(slot, notes, leaves)
        one = _ingredient_of(leaves)
        if one is None:
            continue
        if item_tags is not None:
            _expand_any_of(one, item_tags)
        k = (one["kind"], one["value"])
        if k not in seen:
            seen.add(k)
            pairs.append(one)
    return pairs


def _load_dump(dump_dir: Path) -> dict:
    records = {}
    for chunk in sorted(dump_dir.glob("recipes_*.json")):
        if "meta" in chunk.name:
            continue
        try:
            for entry in json.loads(chunk.read_text("utf-8")):
                rid = entry.get("id", "")
                if not rid:
                    continue
                data = entry.get("data") or entry
                result_item, result_count = _get_result(data)
                mod = rid.split(":")[0] if ":" in rid else "unknown"
                records[rid] = {
                    "id": rid,
                    "type": entry.get("type", data.get("type", "unknown")),
                    "mod": mod,
                    "result_item": result_item,
                    "result_count": result_count,
                    "ingredients": _extract_ingredients(data),
                    "source": "dump",
                    "conditions_met": 1,
                }
        except (json.JSONDecodeError, OSError):
            continue
    return records





def _recipe_record(rid, data, rtype, source, conditions_met, notes, item_tags):
    result_item, result_count = _get_result(data)
    return {
        "id": rid,
        "type": rtype,
        "mod": rid.split(":")[0] if ":" in rid else "unknown",
        "result_item": result_item,
        "result_count": result_count,
        "ingredients": _extract_ingredients(data, notes, item_tags),
        "source": source,
        "conditions_met": conditions_met,
    }


OVERRIDE_REPORT_CAP = 500


def _layer_winners(layers, subdirs, name_of):
    """id -> (layer, data) of the highest layer defining it, plus the override
    list [{id, winner, losers}] for ids defined by several layers."""
    winners = {}
    history = defaultdict(list)
    for layer in layers:
        for modid, path, data in iter_data_files(layer.handle, subdirs):
            rid = name_of(modid, path)
            if rid is None:
                continue
            winners[rid] = (layer, data)
            if layer.label not in history[rid]:
                history[rid].append(layer.label)
    overrides = [
        {"id": rid, "winner": labels[-1], "losers": labels[:-1]}
        for rid, labels in history.items()
        if len(labels) > 1
    ]
    return winners, sorted(overrides, key=lambda o: o["id"])


def _recipe_name(modid, path):
    parts = path.split("/")
    return "%s:%s" % (parts[1], "/".join(parts[3:]).replace(".json", ""))


def extract_recipes(jars, installed: set, dump_dir=None, ctx=None, report=None, item_tags=None):
    """Recipes in load order: when several layers define one recipe id the
    highest wins, then its conditions are evaluated; a recipe whose
    conditions fail is dropped (it does not fall back to a lower layer, like the
    game). `report` receives overridden/dropped bookkeeping."""
    ctx = ctx or CondCtx(installed)
    report = report if report is not None else {}
    layers = _as_layers(jars)
    winners, overrides = _layer_winners(layers, RECIPE_DIRS, _recipe_name)
    report["overridden_recipes_total"] = len(overrides)
    report["overridden_recipes"] = overrides[:OVERRIDE_REPORT_CAP]
    dropped = 0
    jar_recs = {}
    for rid, (layer, data) in winners.items():
        if not isinstance(data, dict):
            continue
        rtype = data.get("type", "unknown")
        if rtype in ("forge:conditional", "porting_lib:conditional", "neoforge:conditional"):
            data = _unwrap_conditional(data, ctx)
            if not isinstance(data, dict):
                dropped += 1
                continue
            rtype = data.get("type", "unknown")
        met = check_conditions(data, ctx)
        if met is False:
            dropped += 1
            continue
        jar_recs[rid] = _recipe_record(rid, data, rtype, layer.kind, 2 if met is None else 1, ctx.notes, item_tags)
    report["recipes_dropped_by_conditions"] = dropped
    if not dump_dir:
        return list(jar_recs.values())
    records = _load_dump(dump_dir)
    for rid, rec in jar_recs.items():
        if rid in records:
            records[rid]["source"] = "dump+jar"
        # a jar recipe missing from the dump was removed by KubeJS - the dump is
        # authoritative and the recipe is dropped
    return list(records.values())


# ===========================================================================
# Vendored from mckg-build @ 9f8dfef — src/mkgraph/extract_loot.py (MIT)
# ===========================================================================

_CATEGORY_MAP = {
    "entities": "mob",
    "entity": "mob",
    "blocks": "block",
    "block": "block",
    "chests": "chest",
    "chest": "chest",
}


def _unwrap_bound(val) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    if isinstance(val, dict):
        if "absolute" in val:
            return int(val["absolute"])
        if "above_bottom" in val:
            return int(val["above_bottom"])
        if "below_top" in val:
            return max(0, 320 - int(val["below_top"]))
    return 1


def _extract_entry(entry: dict, drops: list):
    etype = entry.get("type", "")
    if etype in ("minecraft:item", "item"):
        item_name = entry.get("name", "")
        if not item_name:
            return
        min_count = max_count = 1
        conditions = []
        for fn in entry.get("functions", []):
            fn_type = fn.get("function", fn.get("type", ""))
            if "count" in fn_type or "set_count" in fn_type:
                cnt = fn.get("count", {})
                if isinstance(cnt, (int, float)):
                    min_count = max_count = int(cnt)
                elif isinstance(cnt, dict):
                    min_count = _unwrap_bound(cnt.get("min", 1))
                    max_count = _unwrap_bound(cnt.get("max", 1))
        for cond in entry.get("conditions", []):
            conditions.append(cond.get("condition", cond.get("type", "")))
        drops.append(
            {
                "item": item_name,
                "min_count": min_count,
                "max_count": max_count,
                "conditions": conditions,
            }
        )
    elif etype in (
        "minecraft:alternatives",
        "alternatives",
        "minecraft:group",
        "group",
        "minecraft:sequence",
        "sequence",
    ):
        for child in entry.get("children", []):
            _extract_entry(child, drops)
    elif etype in ("minecraft:tag", "tag"):
        tag = entry.get("name", "")
        if tag:
            drops.append(
                {"item": "#" + tag, "min_count": 1, "max_count": 1, "conditions": []}
            )


def _extract_drops(data: dict) -> list:
    drops = []
    for pool in data.get("pools", []):
        for entry in pool.get("entries", []):
            _extract_entry(entry, drops)
    return drops


def _iter_loot_files(handle, source_label: str, ctx=None):
    for modid, path, data in iter_data_files(handle, LOOT_DIRS):
        parts = path.split("/")
        if len(parts) < 5 or not isinstance(data, dict):
            continue
        category = _CATEGORY_MAP.get(parts[3], "other")
        name = "/".join(parts[3:]).replace(".json", "")
        yield {
            "id": "%s:%s" % (modid, name),
            "category": category,
            "mod": modid,
            "drops": _extract_drops(data),
            "source": source_label,
            "dead": ctx is not None and check_conditions(data, ctx) is False,
        }


def extract_loot(jars, vanilla_dir=None, ctx=None, report=None):
    """Loot tables in load order: the highest layer's table replaces lower ones
    (loot tables never merge); one with failing conditions leaves none."""
    seen = {}
    history = defaultdict(list)
    for layer in _as_layers(jars, vanilla_dir):
        for rec in _iter_loot_files(layer.handle, layer.label, ctx):
            seen[rec["id"]] = rec
            history[rec["id"]].append(layer.label)
    if report is not None:
        ov = [
            {"id": i, "winner": h[-1], "losers": h[:-1]}
            for i, h in sorted(history.items())
            if len(h) > 1
        ]
        report["overridden_loot_total"] = len(ov)
        report["overridden_loot"] = ov[:OVERRIDE_REPORT_CAP]
    return [r for r in seen.values() if not r["dead"]]


# ===========================================================================
# [pack_graph] additions: jar discovery (incl. nested jarjar), lang items,
# recipe graph, tiers, reward palettes, JSON output.
# ===========================================================================


# ===========================================================================
# Data layers: load order, base layer, kubejs/data, global datapacks
# ===========================================================================


class Layer:
    """One data source, listed lowest priority first. `kind` is vanilla |
    neoforge | jar | datapack | kubejs; `handle` a (label, ZipFile) or a directory
    that holds data/."""

    __slots__ = ("label", "kind", "handle")

    def __init__(self, label, kind, handle):
        self.label, self.kind, self.handle = label, kind, handle


def _label_of(handle) -> str:
    return handle[0] if isinstance(handle, tuple) else Path(handle).name


def _as_layers(jars, vanilla_dir=None) -> list:
    """Accept raw jar handles and/or Layers; `vanilla_dir` becomes the lowest layer."""
    out = []
    if vanilla_dir:
        out.append(Layer("vanilla", "vanilla", Path(vanilla_dir)))
    for j in jars:
        out.append(j if isinstance(j, Layer) else Layer(_label_of(j), "jar", j))
    return out


def _parse_mods_toml(raw: str) -> dict:
    """{'mods': [modId...], 'deps': [(owner, modId, ordering, required)]}.
    tomllib first; a tolerant regex pass for the many hand-broken mods.toml files."""
    mods, deps = [], []
    try:
        import tomllib

        doc = tomllib.loads(raw)
        mods = [m.get("modId") for m in doc.get("mods", []) if isinstance(m, dict) and m.get("modId")]
        for owner, lst in (doc.get("dependencies") or {}).items():
            if not isinstance(lst, list):
                continue
            for d in lst:
                if not isinstance(d, dict) or not d.get("modId"):
                    continue
                required = d.get("type", "required" if d.get("mandatory", True) else "optional") == "required"
                deps.append((owner, d["modId"], str(d.get("ordering", "NONE")).upper(), required))
        return {"mods": mods, "deps": deps}
    except Exception:
        pass
    mods = re.findall(r'(?m)^\s*modId\s*=\s*["\']([^"\']+)["\']', raw.split("[[dependencies", 1)[0])
    for m in re.finditer(r"\[\[dependencies\.([^\]\s]+)\]\](.*?)(?=^\s*\[\[|\Z)", raw, re.S | re.M):
        body = m.group(2)
        mid = re.search(r'modId\s*=\s*["\']([^"\']+)["\']', body)
        if not mid:
            continue
        order = re.search(r'ordering\s*=\s*["\'](\w+)["\']', body)
        typ = re.search(r'type\s*=\s*["\'](\w+)["\']', body)
        mand = re.search(r"mandatory\s*=\s*(true|false)", body)
        required = (typ.group(1) == "required") if typ else (mand.group(1) == "true" if mand else True)
        deps.append((m.group(1), mid.group(1), (order.group(1) if order else "NONE").upper(), required))
    return {"mods": mods, "deps": deps}


def _jar_mod_info(jar) -> dict:
    try:
        with _zip_of(jar) as z:
            names = set(z.namelist())
            for p in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if p in names:
                    return _parse_mods_toml(z.read(p).decode("utf-8", errors="replace"))
    except Exception:
        pass
    return {"mods": [], "deps": []}


# Real NeoForge (FML ModSorter) only orders mods by explicit `ordering = "BEFORE" |
# "AFTER"`. Packs and the task brief assume "a mod that depends on another loads
# after it", so a *required* dependency with ordering NONE adds a soft AFTER edge
# too. Set False for strict FML behaviour. Ties and cycles fall back to mod id
# order (alphabetical), which is what we believe FML does but could not verify
# from source here.
IMPLICIT_DEPENDENCY_ORDER = True


def order_jars(jars, implicit=None):
    """Mod jars in datapack load order (lowest priority first; later wins).

    Topological order over each jar's dependency declarations, ties broken by
    the jar's lowest mod id. Returns (ordered jars, info)."""
    import heapq

    implicit = IMPLICIT_DEPENDENCY_ORDER if implicit is None else implicit
    infos = [_jar_mod_info(j) for j in jars]
    keys = []
    owner = {}  # mod id -> jar index
    for i, (j, info) in enumerate(zip(jars, infos)):
        ids = info["mods"] or [m for m in read_modids(j)]
        keys.append((min(ids).lower() if ids else _label_of(j).lower(), _label_of(j)))
        for m in ids:
            owner.setdefault(m, i)
    succ = defaultdict(set)
    indeg = [0] * len(jars)
    edges = 0

    def add(a, b):
        nonlocal edges
        if a != b and b not in succ[a]:
            succ[a].add(b)
            indeg[b] += 1
            edges += 1

    for i, info in enumerate(infos):
        own = set(info["mods"])
        for dep_owner, dep_id, ordering, required in info["deps"]:
            if dep_owner not in own or dep_id not in owner:
                continue
            j = owner[dep_id]
            if ordering == "AFTER" or (ordering not in ("BEFORE",) and implicit and required):
                add(j, i)
            elif ordering == "BEFORE":
                add(i, j)
    heap = [(keys[i], i) for i in range(len(jars)) if indeg[i] == 0]
    heapq.heapify(heap)
    done, order, cycle_breaks = set(), [], 0
    while len(order) < len(jars):
        if not heap:  # dependency cycle: release the alphabetically first jar
            cycle_breaks += 1
            rest = min((keys[i], i) for i in range(len(jars)) if i not in done)
            indeg[rest[1]] = 0
            heapq.heappush(heap, rest)
        k, i = heapq.heappop(heap)
        if i in done:
            continue
        done.add(i)
        order.append(i)
        for n in sorted(succ[i]):
            indeg[n] -= 1
            if indeg[n] == 0 and n not in done:
                heapq.heappush(heap, (keys[n], n))
    info = {
        "policy": "topological (explicit ordering%s), ties by mod id" % (" + required deps" if implicit else ""),
        "edges": edges,
        "cycle_breaks": cycle_breaks,
    }
    return [jars[i] for i in order], info


PRISM_LIBRARIES = Path.home() / ".local/share/PrismLauncher/libraries"


def _pack_versions(pack_root) -> dict:
    """{"minecraft": ..., "neoforge": ...} pinned by the pack: pack.toml [versions]
    (packwiz) or riven.json minecraft + loader.version (Riven, loader.type neoforge)."""
    out = {}
    if not pack_root:
        return out
    riven_json = Path(pack_root) / "riven.json"
    if riven_json.is_file():
        try:
            data = json.loads(riven_json.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        loader = data.get("loader") if isinstance(data, dict) else None
        if isinstance(data, dict) and data.get("minecraft"):
            out["minecraft"] = str(data["minecraft"])
        if isinstance(loader, dict) and str(loader.get("type") or "").lower() == "neoforge" and loader.get("version"):
            out["neoforge"] = str(loader["version"])
        return out
    toml = Path(pack_root) / "pack.toml"
    if not toml.is_file():
        return out
    sect = re.search(r"(?ms)^\[versions\](.*?)(?=^\[|\Z)", toml.read_text("utf-8", errors="replace"))
    for k, v in re.findall(r'(?m)^\s*([\w-]+)\s*=\s*"([^"]*)"', sect.group(1) if sect else ""):
        out[k] = v
    return out


def find_base_jars(pack_root=None, vanilla_jar=None, neoforge_jar=None) -> dict:
    """Vanilla client jar + NeoForge universal jar for the pack's pinned versions
    from the Prism libraries folder (read-only), or explicit paths. Missing jars
    degrade to None plus a note."""
    ver = _pack_versions(pack_root)
    notes = []
    found = {}
    for name, explicit, rel in (
        ("vanilla", vanilla_jar,
         lambda: PRISM_LIBRARIES / "com/mojang/minecraft/{0}/minecraft-{0}-client.jar".format(ver["minecraft"]) if ver.get("minecraft") else None),
        ("neoforge", neoforge_jar,
         lambda: PRISM_LIBRARIES / "net/neoforged/neoforge/{0}/neoforge-{0}-universal.jar".format(ver["neoforge"]) if ver.get("neoforge") else None),
    ):
        path = Path(explicit) if explicit else rel()
        if path is not None and path.is_file():
            found[name] = path
        else:
            found[name] = None
            notes.append(
                "no %s jar (%s): that base layer is skipped"
                % (name, "not found at %s" % path if path else "pass --%s-jar or a pack.toml [versions] / riven.json with the version" % name)
            )
    found["notes"] = notes
    return found


def open_base_layers(vanilla_jar=None, neoforge_jar=None) -> list:
    layers = []
    for kind, p in (("vanilla", vanilla_jar), ("neoforge", neoforge_jar)):
        if p and Path(p).is_file():
            try:
                layers.append(Layer(Path(p).name, kind, (Path(p).name, zipfile.ZipFile(p))))
            except zipfile.BadZipFile:
                pass
    return layers


# Global datapack loaders that read a folder of datapacks for every world.
# Moonlight is verified against the jar (CommonConfigs: `global_datapacks_folder`,
# default "moonlight-global-datapacks", resolved against the game dir). Paxi's
# config/paxi/datapacks is from its documentation, not verified.
def _moonlight_folder(root: Path):
    cfg = root / "config" / "moonlight-common.toml"
    folder = "moonlight-global-datapacks"
    if cfg.is_file():
        m = re.search(r'(?m)^\s*global_datapacks_folder\s*=\s*"([^"]*)"', cfg.read_text("utf-8", errors="replace"))
        if m:
            folder = m.group(1)
    return root / folder if folder else None


GLOBAL_DATAPACK_LOADERS = (
    ("moonlight", _moonlight_folder),
    ("paxi", lambda root: root / "config" / "paxi" / "datapacks"),
)


def _datapack_entries(folder: Path):
    """Datapacks inside `folder` (dirs, .zip, .jar), or the folder itself when it is a pack."""
    if (folder / "data").is_dir():
        yield folder
        return
    for p in sorted(folder.iterdir()):
        if p.is_dir() or p.suffix in (".zip", ".jar"):
            yield p


def find_data_layers(game_roots, installed, extra_dirs=()):
    """(layers, notes): global datapacks that a loader in the pack really reads,
    explicit --datapack-dir folders, then <game>/kubejs/data on top.
    Returns Layers whose handles are directories or opened zips (caller closes)."""
    layers, notes = [], []
    roots = [Path(r) for r in game_roots if r and Path(r).is_dir()]

    def add_pack(p: Path, kind, label):
        if p.is_dir():
            layers.append(Layer(label, kind, p))
        else:
            try:
                layers.append(Layer(label, kind, (p.name, zipfile.ZipFile(p))))
            except zipfile.BadZipFile:
                notes.append("%s is not a readable zip" % p)

    for loader, folder_of in GLOBAL_DATAPACK_LOADERS:
        if loader not in installed:
            continue
        for root in roots:
            folder = folder_of(root)
            if folder and folder.is_dir():
                for p in _datapack_entries(folder):
                    add_pack(p, "datapack", "datapack:%s/%s" % (loader, p.name))
                break
        else:
            notes.append("%s is installed but its global datapack folder does not exist" % loader)
    for d in extra_dirs:
        d = Path(d)
        if d.is_dir():
            for p in _datapack_entries(d):
                add_pack(p, "datapack", "datapack:%s" % p.name)
        else:
            notes.append("--datapack-dir %s is not a directory" % d)
    for root in roots:
        if (root / "kubejs" / "data").is_dir():
            layers.append(Layer("kubejs/data", "kubejs", root / "kubejs"))
            break
    return layers, notes


def _item_models(layers) -> set:
    """Item ids that have a model file assets/<ns>/models/item/<name>.json."""
    out = set()
    for layer in layers:
        if not isinstance(layer.handle, tuple):
            continue
        try:
            names = layer.handle[1].namelist()
        except Exception:
            continue
        for n in names:
            parts = n.split("/")
            if len(parts) >= 5 and parts[0] == "assets" and parts[2] == "models" and parts[3] == "item" and n.endswith(".json"):
                out.add("%s:%s" % (parts[1], "/".join(parts[4:])[:-5]))
    return out


def _collect_jars(mods_dir: Path):
    """Top-level jars + one level of META-INF/jarjar/ nesting. [pack_graph]"""
    handles = [
        (p.name, zipfile.ZipFile(p))
        for p in sorted(mods_dir.glob("*.jar"))
        if p.is_file()
    ]
    nested = []
    for name, zf in handles:
        try:
            for n in zf.namelist():
                if n.startswith("META-INF/jarjar/") and n.endswith(".jar"):
                    try:
                        nested.append(
                            (n.rsplit("/", 1)[-1], zipfile.ZipFile(BytesIO(zf.read(n))))
                        )
                    except Exception:
                        pass
        except Exception:
            pass
    handles += nested
    return handles


def _lang_items(jars):
    """namespace -> {item_id: display_name} from `item.<ns>.<name>` and
    `block.<ns>.<name>` lang keys. Longer keys (`item.ns.name.tooltip`, `.desc` ...)
    are sub-keys of an item, not items, and are skipped. `jars` are (label, ZipFile)."""
    out = defaultdict(dict)
    for label, zf in jars:
        try:
            names = zf.namelist()
        except Exception:
            continue
        for n in names:
            if not (
                n.endswith(".json")
                and n.startswith("assets/")
                and "/lang/" in n
                and n.rsplit("/", 1)[-1].startswith("en_us")
            ):
                continue
            ns = n.split("/")[1]
            try:
                lang = json.loads(zf.read(n))
            except Exception:
                continue
            bucket = out[ns]
            for key, value in lang.items():
                if key.startswith(("item.", "block.")) and isinstance(value, str):
                    rest = key.split(".", 1)[1]
                    if rest.count(".") != 1:
                        continue
                    bucket[rest.replace(".", ":", 1)] = value
    return out


def _toml_mods_block(text: str) -> str:
    """The body of the first [[mods]] table (the whole text when there is none)."""
    m = re.search(r"(?m)^\s*\[\[\s*mods\s*\]\]\s*$", text)
    if not m:
        return text
    rest = text[m.end():]
    nxt = re.search(r"(?m)^\s*\[", rest)
    return rest[: nxt.start()] if nxt else rest


def _toml_field(text: str, key: str) -> str:
    """Extract a TOML string value (single-line or triple-quoted multiline)."""
    m = re.search(
        r'(?ms)^\s*%s\s*=\s*(?P<q>"""|\'\'\')(.*?)(?P=q)' % re.escape(key), text
    )
    if m:
        return m.group(2).strip()
    m = re.search(r'(?m)^\s*%s\s*=\s*"([^"\\]*(?:\\.[^"\\]*)*)"' % re.escape(key), text)
    if m:
        return m.group(1).strip().replace('\\"', '"')
    m = re.search(r"(?m)^\s*%s\s*=\s*'([^']*)'" % re.escape(key), text)
    if m:
        return m.group(1).strip()
    return ""


def _clean_text(value: str, limit: int = 600) -> str:
    """Collapse whitespace and trim to a compact single paragraph."""
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    return text


def _normalize_authors(value) -> list[str]:
    out = []
    if isinstance(value, str):
        parts = re.split(r"[,/&]|\band\b", value)
        for p in parts:
            p = p.strip()
            if p:
                out.append(p)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                if item.strip():
                    out.append(item.strip())
            elif isinstance(item, dict):
                name = item.get("name") or item.get("id")
                if isinstance(name, str) and name.strip():
                    out.append(name.strip())
    elif isinstance(value, dict):
        # quilt contributors: {name: role/...} or {name: {...}}
        for k, v in value.items():
            if isinstance(k, str) and k.strip():
                out.append(k.strip())
    # dedupe, keep order
    seen = set()
    deduped = []
    for a in out:
        k = a.lower()
        if k in seen:
            continue
        seen.add(k)
        deduped.append(a)
    return deduped


def _normalize_depends(value) -> list[str]:
    if isinstance(value, dict):
        items = list(value.keys())
    elif isinstance(value, list):
        items = []
        for item in value:
            if isinstance(item, str):
                items.append(item)
            elif isinstance(item, dict):
                mid = item.get("id") or item.get("modId")
                if isinstance(mid, str):
                    items.append(mid)
    else:
        return []
    skip = {
        "minecraft", "java", "forge", "neoforge", "fabricloader",
        "fabric", "fabric-api", "quilt_loader", "quilt_base",
    }
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, str):
            continue
        mid = item.strip()
        if not mid or mid.lower() in skip or mid.lower().startswith("fabric-"):
            continue
        k = mid.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(mid)
    return out


def _extract_mod_metadata(label: str, zf) -> dict:
    """Extract human/agent-useful mod metadata from a mod jar."""
    meta = {
        "id": label,
        "name": label,
        "version": "",
        "description": "",
        "authors": [],
        "homepage": "",
        "sources": "",
        "issues": "",
        "license": "",
        "environment": "",
        "depends": [],
        "jar": label,
    }
    try:
        names = set(zf.namelist())
    except Exception:
        return meta

    def _pick_url(*vals):
        for v in vals:
            if isinstance(v, str) and v.strip():
                return v.strip()
        return ""

    try:
        if "fabric.mod.json" in names:
            data = json.loads(zf.read("fabric.mod.json"))
            meta["id"] = str(data.get("id") or meta["id"])
            meta["name"] = str(data.get("name") or meta["id"])
            meta["version"] = str(data.get("version") or "")
            meta["description"] = _clean_text(data.get("description") or "")
            meta["authors"] = _normalize_authors(data.get("authors"))
            contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
            meta["homepage"] = _pick_url(contact.get("homepage"), contact.get("website"))
            meta["sources"] = _pick_url(contact.get("sources"), contact.get("source"), contact.get("repo"))
            meta["issues"] = _pick_url(contact.get("issues"))
            lic = data.get("license")
            if isinstance(lic, list):
                meta["license"] = ", ".join(str(x) for x in lic if str(x).strip())
            elif isinstance(lic, str):
                meta["license"] = lic.strip()
            meta["environment"] = str(data.get("environment") or "").strip()
            meta["depends"] = _normalize_depends(data.get("depends"))
            return meta

        if "quilt.mod.json" in names:
            data = json.loads(zf.read("quilt.mod.json"))
            ql = data.get("quilt_loader") if isinstance(data.get("quilt_loader"), dict) else {}
            qmeta = ql.get("metadata") if isinstance(ql.get("metadata"), dict) else {}
            meta["id"] = str(ql.get("id") or meta["id"])
            meta["name"] = str(qmeta.get("name") or meta["id"])
            meta["version"] = str(ql.get("version") or "")
            meta["description"] = _clean_text(qmeta.get("description") or "")
            meta["authors"] = _normalize_authors(qmeta.get("contributors"))
            contact = qmeta.get("contact") if isinstance(qmeta.get("contact"), dict) else {}
            meta["homepage"] = _pick_url(contact.get("homepage"), contact.get("website"))
            meta["sources"] = _pick_url(contact.get("sources"), contact.get("source"), contact.get("repo"))
            meta["issues"] = _pick_url(contact.get("issues"))
            lic = qmeta.get("license")
            if isinstance(lic, list):
                meta["license"] = ", ".join(str(x) for x in lic if str(x).strip())
            elif isinstance(lic, str):
                meta["license"] = lic.strip()
            meta["depends"] = _normalize_depends(ql.get("depends"))
            return meta

        for mf in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
            if mf not in names:
                continue
            text = zf.read(mf).decode("utf-8", "replace")
            # read the mod's own fields from its [[mods]] block: [[dependencies.x]]
            # blocks may come first and carry modId = "minecraft" (Controlify)
            block = _toml_mods_block(text)
            mid = _toml_field(block, "modId") or re.search(r'(?m)^\s*modId\s*=\s*"([^"]+)"', block)
            if hasattr(mid, "group"):
                mid = mid.group(1)
            disp = _toml_field(block, "displayName")
            ver = _toml_field(block, "version")
            desc = _toml_field(block, "description")
            authors = _toml_field(block, "authors") or _toml_field(text, "authors")
            homepage = _toml_field(block, "displayURL") or _toml_field(text, "displayURL")
            issues = _toml_field(text, "issueTrackerURL")
            lic = _toml_field(text, "license")
            meta["id"] = str(mid or meta["id"])
            meta["name"] = str(disp or meta["id"])
            meta["version"] = str(ver or "")
            meta["description"] = _clean_text(desc)
            meta["authors"] = _normalize_authors(authors)
            meta["homepage"] = _pick_url(homepage)
            meta["issues"] = _pick_url(issues)
            meta["license"] = str(lic or "").strip()
            # collect dependency modIds from [[dependencies.<modid>]] blocks (lightweight)
            dep_ids = []
            for m in re.finditer(r'(?m)^\s*modId\s*=\s*"([^"]+)"', text):
                dep_ids.append(m.group(1))
            # first modId is usually the mod itself
            self_id = str(meta["id"]).lower()
            meta["depends"] = _normalize_depends([d for d in dep_ids if d.lower() != self_id])
            return meta

        if "mcmod.info" in names:
            data = json.loads(zf.read("mcmod.info"))
            if isinstance(data, list) and data:
                data = data[0]
            if isinstance(data, dict):
                meta["id"] = str(data.get("modid") or data.get("modId") or meta["id"])
                meta["name"] = str(data.get("name") or meta["id"])
                meta["version"] = str(data.get("version") or "")
                meta["description"] = _clean_text(data.get("description") or "")
                meta["authors"] = _normalize_authors(data.get("authorList") or data.get("authors"))
                meta["homepage"] = _pick_url(data.get("url"))
                meta["license"] = str(data.get("license") or "").strip()
                return meta
    except Exception:
        pass
    return meta

def jar_signature(mods_dir) -> str:
    """Names and sizes of the top-level jars; tells whether a graph is stale."""
    jars = sorted(Path(mods_dir).glob("*.jar"))
    text = "\n".join("%s:%d" % (p.name, p.stat().st_size) for p in jars)
    return hashlib.sha256(text.encode()).hexdigest()


def dump_signature(dump_dir) -> str:
    """Content hash of the KubeJS recipe dump chunks ('' when there are none)."""
    h = hashlib.sha256()
    chunks = sorted(Path(dump_dir).glob("recipes_*.json"))
    for p in chunks:
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest() if chunks else ""


def _vanilla_lang_items(vanilla_dir) -> dict:
    """item_id -> display name from <vanilla-dir>/assets/minecraft/lang/en_us.json."""
    if not vanilla_dir:
        return {}
    path = Path(vanilla_dir) / "assets" / "minecraft" / "lang" / "en_us.json"
    if not path.is_file():
        return {}
    lang = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for key, value in lang.items():
        parts = key.split(".")
        if len(parts) == 3 and parts[0] in ("item", "block") and parts[1] == "minecraft":
            out["minecraft:" + parts[2]] = value
    return out


def _snake_name(simple: str) -> str:
    """CamelCase class simple name -> snake_case (Objective/Reward suffixes stripped)."""
    for suf in ("Objective", "Reward"):
        if simple.endswith(suf) and simple != suf:
            simple = simple[: -len(suf)]
            break
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", simple).lower()


def _pool_tokens(zf, name: str) -> set:
    """snake_case identifier strings from a class file's constant pool.

    Parses the constant pool for exact UTF8 entries (no byte-run guessing),
    then keeps plain snake_case identifiers: Java identifiers in these
    classes are camelCase or contain '/', so what remains is the mod's own
    JSON/NBT key vocabulary (plus a few local-variable names — harmless here,
    the vocabulary is advisory and only ever makes checks more permissive).
    """
    try:
        data = zf.read(name)
    except Exception:
        return set()
    if data[:4] != b"\xca\xfe\xba\xbe" or len(data) < 10:
        return set()
    count = int.from_bytes(data[8:10], "big")
    toks, i, slot, n = set(), 10, 1, len(data)
    while slot < count and i + 1 <= n:
        tag = data[i]
        i += 1
        if tag == 1:  # Utf8
            ln = int.from_bytes(data[i : i + 2], "big")
            i += 2
            s = data[i : i + ln].decode("utf-8", "ignore")
            i += ln
            if "/" not in s and re.fullmatch(r"[a-z][a-z0-9_]{2,}", s):
                toks.add(s)
            slot += 1
            continue
        if tag in (3, 4):  # Integer, Float
            i += 4
        elif tag in (5, 6):  # Long, Double (two pool slots)
            i += 8
            slot += 1
        elif tag in (9, 10, 11, 12, 17, 18):  # refs, NameAndType, Dynamic
            i += 4
        elif tag == 15:  # MethodHandle
            i += 3
        else:  # 7 Class, 8 String, 16 MethodType, 19 Module, 20 Package
            i += 2
        slot += 1
    return toks


def extract_questlog_schema(mods_dir, mods_meta=None) -> dict:
    """Extract the Questlog mod's real objective/reward schema from its jar.

    Returns {"jar": None} when no Questlog jar is in the pack, else:
      {jar, version, objective_types, reward_types, objective_fields,
       reward_fields, objective_common, reward_common}

    Registered type ids come from the lang file's editor-label keys
    (`questlog.(objective|reward).default.*`), unioned with the concrete
    objective/reward class names that the registry classes reference.
    Per-type field vocabulary comes from the classes' constant pools plus
    the keys used by the jar's own preset JSONs (`assets/questlog/presets/`).
    This is the mod's *allowed* field set (advisory, for typo detection) —
    required-field rules still come from the validator's own table.
    """
    jar_path = None
    for j in sorted(Path(mods_dir).glob("*.jar")):
        if "questlog" in j.name.lower():
            jar_path = j
            break
    if jar_path is None:
        return {"jar": None}
    version = ""
    for m in mods_meta or []:
        if isinstance(m, dict) and m.get("id") == "questlog":
            version = m.get("version") or ""
    if not version:
        mv = re.search(r"-(\d[\w.]*)\.jar$", jar_path.name)
        version = mv.group(1) if mv else ""
    try:
        zf = zipfile.ZipFile(jar_path)
    except Exception as e:
        return {"jar": jar_path.name, "version": version, "error": str(e)}
    with zf:
        names = zf.namelist()
        lang_types = {"objective": set(), "reward": set()}
        if "assets/questlog/lang/en_us.json" in names:
            try:
                lang = json.loads(zf.read("assets/questlog/lang/en_us.json"))
            except Exception:
                lang = {}
            for k in lang:
                m = re.match(r"questlog\.(objective|reward)\.default\.(.+)$", k)
                if not m:
                    continue
                segs = m.group(2).split(".")
                t = (
                    segs[0]
                    if segs[0] != "questlog"
                    else (segs[1] if len(segs) > 1 else None)
                )
                if t:
                    lang_types[m.group(1)].add(t)
        reg_tokens = set()
        for cand in names:
            if cand.rsplit("/", 1)[-1] in (
                "QuestObjectiveRegistry.class",
                "QuestRewardRegistry.class",
            ):
                reg_tokens |= _pool_tokens(zf, cand)

        # pass 1: candidate type ids from concrete class names, accepted when
        # the registry classes reference them (catches types with no lang key)
        candidates = {"objective": set(), "reward": set()}
        class_tokens = {}
        for cand in sorted(names):
            if "/quests/objectives/" in cand and cand.endswith(".class"):
                kind = "objective"
            elif "/quests/rewards/" in cand and cand.endswith(".class"):
                kind = "reward"
            else:
                continue
            simple = cand.rsplit("/", 1)[-1][: -len(".class")]
            if "$" in simple or simple in (
                "Objective",
                "Reward",
                "ObjectiveListeners",
            ):
                continue
            toks = _pool_tokens(zf, cand)
            toks.discard("questlog")
            class_tokens[(kind, simple)] = toks
            if not simple.startswith("Abstract"):
                candidates[kind].add(_snake_name(simple))
        types = {
            kind: lang_types[kind] | {c for c in candidates[kind] if c in reg_tokens}
            for kind in ("objective", "reward")
        }

        # pass 2: field vocabulary per type
        common = {"objective": set(), "reward": set()}
        fields = {"objective": {}, "reward": {}}
        # the display-data layer reads authoring-visible fields of its own
        # (name, icon, title, sound, ...)
        for cand in names:
            if cand.endswith("display/ObjectiveDisplayData.class"):
                common["objective"] |= _pool_tokens(zf, cand)
            elif cand.endswith("display/RewardDisplayData.class"):
                common["reward"] |= _pool_tokens(zf, cand)
        for (kind, simple), toks in sorted(class_tokens.items()):
            if simple in ("Objective", "Reward"):
                common[kind] |= toks
                continue
            if simple.startswith("Abstract"):
                # abstract base (AbstractBlockObjective etc.): its fields
                # belong to every registered type sharing the content word
                word = _snake_name(simple[len("Abstract") :])
                for t in types[kind]:
                    if t == word or t.startswith(word + "_"):
                        fields[kind].setdefault(t, set()).update(toks)
                continue
            cand_type = _snake_name(simple)
            if cand_type not in types[kind]:
                matches = [
                    t
                    for t in sorted(types[kind])
                    if cand_type.startswith(t) and len(t) >= 4
                ]
                if len(matches) != 1:
                    continue  # cannot map this class to a registered type
                cand_type = matches[0]
            fields[kind].setdefault(cand_type, set()).update(toks)

        # the jar's preset JSONs use the canonical authoring keys
        for cand in sorted(names):
            m = re.match(
                r"assets/questlog/presets/(objectives|rewards)/\w+\.json$", cand
            )
            if not m:
                continue
            try:
                data = json.loads(zf.read(cand))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            kind = "objective" if m.group(1) == "objectives" else "reward"
            t = str(data.get("type", "")).replace("questlog:", "")
            keys = {
                k for k in data if k not in ("type", "title", "description", "name")
            }
            if t in types[kind]:
                fields[kind].setdefault(t, set()).update(keys)
            common[kind] |= keys

        return {
            "jar": jar_path.name,
            "version": version,
            "objective_types": sorted(types["objective"]),
            "reward_types": sorted(types["reward"]),
            "objective_common": sorted(common["objective"]),
            "reward_common": sorted(common["reward"]),
            "objective_fields": {t: sorted(v) for t, v in fields["objective"].items()},
            "reward_fields": {t: sorted(v) for t, v in fields["reward"].items()},
        }


# ===========================================================================
# jar scan -> Model
# ===========================================================================


def scan_jar_metadata(jars):
    """Per-jar mod metadata plus each jar's declared asset/data namespaces."""
    mods = []
    mod_namespaces = []
    for label, zf in jars:
        mods.append(_extract_mod_metadata(label, zf))
        nss = set()
        try:
            for name in zf.namelist():
                parts = name.split("/")
                if len(parts) >= 3 and parts[0] in ("assets", "data") and parts[1]:
                    nss.add(parts[1])
        except Exception:
            pass
        mod_namespaces.append(nss)
    return mods, mod_namespaces


def load_tags(jars, vanilla_dir, layers=None):
    """(item_tags {tag id: set of ids}, all tags {(registry, id): ids}), merged in
    load order. `layers` (optional) are extra Layers placed around the mod jars."""
    ordered, _info = order_jars(list(jars))
    raw_tags = extract_tags(list(layers or []) + _as_layers(ordered), vanilla_dir)
    tags_map = resolve_nested(resolve_tags(raw_tags))
    item_tags = {fid: ids for (registry, fid), ids in tags_map.items() if registry == "item"}
    return item_tags, tags_map


def load_model(jars, dump_dir=None, vanilla_dir=None, include_loot=True,
               vanilla_jar=None, neoforge_jar=None, game_roots=(), datapack_dirs=()):
    """Full jar scan -> (Model, mods, mod_namespaces).

    Layers, lowest first: vanilla_dir, vanilla client jar, NeoForge universal
    jar, mod jars in dependency order, global datapacks, kubejs/data."""
    installed = build_installed_modids(jars)
    ordered, order_info = order_jars(list(jars))
    base = open_base_layers(vanilla_jar, neoforge_jar)
    data_layers, data_notes = find_data_layers(game_roots, installed, datapack_dirs)
    try:
        return _load_model(jars, ordered, order_info, base, data_layers, data_notes,
                           installed, dump_dir, vanilla_dir, include_loot)
    finally:
        for layer in base + data_layers:
            if isinstance(layer.handle, tuple):
                try:
                    layer.handle[1].close()
                except Exception:
                    pass


def _load_model(jars, ordered, order_info, base, data_layers, data_notes,
                installed, dump_dir, vanilla_dir, include_loot):
    layers = (
        ([Layer("vanilla", "vanilla", Path(vanilla_dir))] if vanilla_dir else [])
        + base
        + _as_layers(ordered)
        + data_layers
    )
    items_lang = _lang_items(list(jars) + [l.handle for l in base])
    vanilla_names = _vanilla_lang_items(vanilla_dir)
    if vanilla_names:
        items_lang.setdefault("minecraft", {}).update(vanilla_names)

    tag_report = []
    raw_tags = extract_tags(layers)
    tags_map = resolve_nested(resolve_tags(raw_tags, tag_report))
    item_tags = {fid: ids for (registry, fid), ids in tags_map.items() if registry == "item"}

    models = _item_models(layers)
    lang_ids = {i for bucket in items_lang.values() for i in bucket}
    ctx = CondCtx(installed, item_tags, models | lang_ids, base_loaded=bool(base or vanilla_dir))
    report = {}
    recipes = extract_recipes(layers, installed, dump_dir, ctx, report, item_tags)
    loot = extract_loot(layers, None, ctx, report) if include_loot else []

    obtainable = defaultdict(list)
    for rec in loot:
        for d in rec["drops"]:
            it = d["item"]
            if it.startswith("#"):
                for resolved in item_tags.get(it[1:], set()):
                    obtainable[resolved].append(rec["id"])
            else:
                obtainable[it].append(rec["id"])

    # Item inventory from real item ids: an item model file is the registry
    # hint; it must be backed by a lang name, a recipe or a loot drop (models
    # also exist for GUI/in-hand sub-models). Namespaces without any item model
    # fall back to those same hints alone.
    plain = lambda v: isinstance(v, str) and ":" in v and not v.startswith(("fluid:", "tag:", "#"))
    hints = set(lang_ids)
    for r in recipes:
        if plain(r.get("result_item")):
            hints.add(r["result_item"])
        hints.update(g["value"] for g in r["ingredients"] if g["kind"] == "item" and plain(g["value"]))
    hints.update(i for i in obtainable if plain(i))
    model_ns = {m.split(":", 1)[0] for m in models}
    inventory = {i for i in hints if i in models or i.split(":", 1)[0] not in model_ns}
    items = defaultdict(set)
    for i in inventory:
        items[i.split(":", 1)[0]].add(i)

    coverage = {
        "recipes_total": len(recipes),
        "recipes_by_source": dict(Counter(r["source"] for r in recipes)),
        "null_result": sum(1 for r in recipes if r.get("result_item") is None),
        "null_result_types": dict(
            Counter(r["type"] for r in recipes if r.get("result_item") is None).most_common(15)
        ),
        "bad_json_files": BAD_JSON[0],
        "tags_resolved": len(item_tags),
        "unresolved_tags": [],
        "loot_tables": len(loot),
        "overridden_recipes": report["overridden_recipes"],
        "overridden_recipes_total": report["overridden_recipes_total"],
        "recipes_dropped_by_conditions": report["recipes_dropped_by_conditions"],
        "unknown_conditions": dict(ctx.unknown),
        "ingredient_approximations": dict(ctx.notes),
        "tags_replaced": tag_report[:OVERRIDE_REPORT_CAP],
        "layers": [{"kind": l.kind, "label": l.label} for l in layers if l.kind != "jar"],
        "mod_load_order": [_label_of(j) for j in ordered],
        "mod_order": order_info,
        "base_layer_notes": data_notes,
        "inventory": {
            "item_models": len(models),
            "lang_ids": len(lang_ids),
            "inventory": len(inventory),
        },
    }
    if include_loot:
        coverage["overridden_loot"] = report["overridden_loot"]
        coverage["overridden_loot_total"] = report["overridden_loot_total"]
    unresolved = set()
    for (_registry, _fid), ids in tags_map.items():
        for v in ids:
            if v.startswith("#"):
                unresolved.add(v[1:])
    coverage["unresolved_tags"] = sorted(unresolved)

    display_names = {}
    for bucket in items_lang.values():
        display_names.update(bucket)

    mods, mod_namespaces = scan_jar_metadata(jars)

    model = gm.Model(source="jar")
    model.items = {ns: sorted(v) for ns, v in items.items()}
    model.display_names = display_names
    model.item_tags = item_tags
    model.tags_out = {
        "%s:%s" % (registry, fid): sorted(v) for (registry, fid), v in tags_map.items()
    }
    model.recipes = [
        {
            "id": r["id"],
            "type": r["type"],
            "mod": r["mod"],
            "result_item": r["result_item"],
            "result_count": r.get("result_count", 1),
            "ingredients": r["ingredients"],
            "source": r["source"],
            "conditions_met": r["conditions_met"],
        }
        for r in recipes
    ]
    model.loot = [
        {"id": l["id"], "category": l["category"], "mod": l["mod"], "drops": l["drops"]}
        for l in loot
    ]
    model.obtainable_from_loot = {k: sorted(set(v)) for k, v in obtainable.items()}
    model.coverage = coverage
    return model, mods, mod_namespaces
