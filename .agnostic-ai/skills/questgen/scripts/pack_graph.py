#!/usr/bin/env python3
"""Offline pack scanner for Questlog quest authoring: items, recipes, tags,
loot, recipe graph, tiers, and reward palettes — one JSON, zero dependencies.

This is a vendored fork of mckg-build (https://github.com/Goldferret/mckg-build,
MIT license, commit 9f8dfef6d38e13ed4116d804a4bbf1227c6af34f): the recipe, tag
and loot extractors are upstream code, stripped of the SurrealDB writer, CLI
framework, villager-trade and worldgen stages, and extended with everything the
quest-authoring skill needs. Sections marked `[pack_graph]` are local additions;
everything else is upstream modulo the nested-JAR support noted inline.

The upstream MIT license text and attribution are in
`THIRD_PARTY_LICENSES.md` at the skill root.

Usage:
    python3 pack_graph.py <mods-folder-or-instance-dir-or-packwiz-pack> [-o out.json]
                          [--dump <kubejs/dumps>] [--vanilla-dir <mcmeta-data>]
                          [--no-loot]

The target may be a `mods/` directory, an instance root containing one, or a
packwiz pack (a directory with `pack.toml`): the pack is staged into an
instance first by packwiz_resolve.py (Java + the packwiz CLI required) and the
graph is written to the stage dir, never into the pack.
`--dump` points at a KubeJS recipe dump (see scripts/zz_recipe_dump.js) and is
authoritative over JAR recipes: script-added recipes appear, removed ones don't.
Vanilla data is NOT downloaded — pass --vanilla-dir (an unpacked mcmeta data
directory) to resolve #minecraft: tags and include vanilla recipes/loot.

The output's `questlog_schema` section carries the Questlog mod's real
objective/reward schema read from its jar (registered type ids, per-type
field vocabulary, mod version) — or `{"jar": null}` plus a loud warning
when the Questlog mod is not in the pack.

Known limits (reported in the output, never approximated):
  - KubeJS scripts that add/remove recipes are invisible without a dump; read
    the scripts separately (see the skill's authoring guide).
  - Some modded recipe types produce no resolvable output item; they are
    counted in `coverage.null_result_types` and contribute no graph edges.
"""

import argparse
import json
import re
import sys
import zipfile
from collections import defaultdict, Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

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


def iter_data_files(jar, subdirs: set) -> Iterator[tuple[str, str, dict]]:
    """Yield (modid, relative_path, parsed_json) for every JSON file inside
    data/<modid>/<subdir>/... in the given JAR (or nested-JAR handle)."""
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


def evaluate_conditions(data: dict, installed: set) -> int:
    """Evaluate neoforge:conditions on a recipe JSON: 1 pass, 0 fail, 2 unknown."""
    conditions = data.get("neoforge:conditions")
    if not conditions:
        return 1
    result = 1
    for cond in conditions:
        ctype = cond.get("type", "")
        if ctype == "neoforge:mod_loaded":
            if cond.get("modid", "") not in installed:
                return 0
        elif ctype in ("neoforge:true",):
            pass
        elif ctype in ("neoforge:false",):
            return 0
        else:
            result = 2
    return result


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


def _iter_tag_files(jar_or_dir, source_label: str):
    if isinstance(jar_or_dir, Path) and jar_or_dir.is_dir():
        tags_root = jar_or_dir / "data"
        if not tags_root.exists():
            return
        for namespace_dir in tags_root.iterdir():
            if not namespace_dir.is_dir():
                continue
            tags_dir = namespace_dir / "tags"
            if not tags_dir.exists():
                continue
            for registry_dir in tags_dir.iterdir():
                if not registry_dir.is_dir():
                    continue
                registry = _REGISTRY_NORM.get(registry_dir.name, registry_dir.name)
                for json_file in registry_dir.rglob("*.json"):
                    rel = json_file.relative_to(registry_dir)
                    name = str(rel).replace("\\", "/")[:-5]
                    try:
                        data = json.loads(json_file.read_text("utf-8"))
                        yield RawTag(
                            registry=registry,
                            namespace=namespace_dir.name,
                            name=name,
                            replace=data.get("replace", False),
                            values=[
                                v for v in data.get("values", []) if isinstance(v, str)
                            ],
                            source=source_label,
                        )
                    except (json.JSONDecodeError, OSError):
                        continue
    else:
        for modid, path, data in iter_data_files(jar_or_dir, TAG_DIRS):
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
                replace=data.get("replace", False),
                values=[v for v in data.get("values", []) if isinstance(v, str)],
                source=jar_or_dir[0]
                if isinstance(jar_or_dir, tuple)
                else jar_or_dir.name,
            )


def extract_tags(jars, vanilla_dir):
    tags = []
    if vanilla_dir:
        tags.extend(_iter_tag_files(vanilla_dir, "vanilla"))
    for jar in jars:
        tags.extend(
            _iter_tag_files(jar, jar[0] if isinstance(jar, tuple) else jar.name)
        )
    return tags


def resolve_tags(raw_tags):
    merged = {}
    for rt in raw_tags:
        key = (rt.registry, "%s:%s" % (rt.namespace, rt.name))
        if rt.replace or key not in merged:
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


def _conditions_met(conditions: list, installed: set) -> bool:
    for cond in conditions:
        ctype = cond.get("type", "")
        if ctype == "forge:mod_loaded":
            if cond.get("modid", "") not in installed:
                return False
        elif ctype == "forge:not":
            inner = cond.get("value", {})
            if inner.get("type") == "forge:mod_loaded":
                if inner.get("modid", "") in installed:
                    return False
    return True


def _unwrap_conditional(data: dict, installed: set):
    for entry in data.get("recipes", []):
        if _conditions_met(entry.get("conditions", []), installed):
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


def _extract_ingredients(data: dict) -> list:
    pairs = []
    seen = set()

    def _add(kind, value):
        k = (kind, value)
        if k not in seen:
            seen.add(k)
            pairs.append({"kind": kind, "value": value})

    def _extract(obj):
        if isinstance(obj, dict):
            if "item" in obj:
                val = obj["item"]
                if isinstance(val, str) and val.startswith("#"):
                    _add("tag", val[1:])
                else:
                    _add("item", val)
            elif "id" in obj:
                val = obj["id"]
                if isinstance(val, str) and val.startswith("#"):
                    _add("tag", val[1:])
                else:
                    _add("item", val)
            elif "tag" in obj:
                _add("tag", obj["tag"])
        elif isinstance(obj, str):
            if obj.startswith("#"):
                _add("tag", obj[1:])
            else:
                _add("item", obj)
        elif isinstance(obj, list):
            for x in obj:
                _extract(x)

    rtype = data.get("type", "")
    if "shaped" in rtype:
        for v in data.get("key", {}).values():
            _extract(v)
    elif "shapeless" in rtype:
        _extract(data.get("ingredients", []))
    elif rtype in (
        "minecraft:smelting",
        "minecraft:blasting",
        "minecraft:smoking",
        "minecraft:campfire_cooking",
    ):
        _extract(data.get("ingredient", {}))
    else:
        _extract(data.get("ingredients", data.get("ingredient", [])))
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


def _iter_jar_recipes(jars, installed: set):
    for jar in jars:
        for modid, path, data in iter_data_files(jar, RECIPE_DIRS):
            parts = path.split("/")
            ns = parts[1]
            recipe_name = "/".join(parts[3:]).replace(".json", "")
            rid = "%s:%s" % (ns, recipe_name)
            rtype = data.get("type", "unknown")
            if rtype in (
                "forge:conditional",
                "porting_lib:conditional",
                "neoforge:conditional",
            ):
                inner = _unwrap_conditional(data, installed)
                if inner is None:
                    continue
                data = inner
                rtype = data.get("type", "unknown")
            result_item, result_count = _get_result(data)
            conditions_met = evaluate_conditions(data, installed)
            mod = rid.split(":")[0] if ":" in rid else "unknown"
            yield {
                "id": rid,
                "type": rtype,
                "mod": mod,
                "result_item": result_item,
                "result_count": result_count,
                "ingredients": _extract_ingredients(data),
                "source": "jar",
                "conditions_met": conditions_met,
            }


def extract_recipes(jars, installed: set, dump_dir=None):
    records = {}
    if dump_dir:
        records = _load_dump(dump_dir)
    for rec in _iter_jar_recipes(jars, installed):
        rid = rec["id"]
        if rid in records:
            # same recipe ID from two sources: dump confirms jar, jar-jar is a
            # cross-jar duplicate (mods shipping overlapping recipes)
            records[rid]["source"] = (
                "dump+jar" if records[rid]["source"].startswith("dump") else "jar+jar"
            )
        elif not dump_dir:
            records[rid] = rec
        # With a dump present, a jar recipe missing from it was removed by
        # KubeJS (or failed its load conditions) - the dump is authoritative
        # and the recipe is dropped.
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


def _iter_loot_files(jar_or_dir, source_label: str):
    if isinstance(jar_or_dir, Path) and jar_or_dir.is_dir():
        loot_root = jar_or_dir / "data"
        if not loot_root.exists():
            return
        for ns_dir in loot_root.iterdir():
            if not ns_dir.is_dir():
                continue
            for loot_dir_name in ("loot_table", "loot_tables"):
                loot_dir = ns_dir / loot_dir_name
                if not loot_dir.exists():
                    continue
                for json_file in loot_dir.rglob("*.json"):
                    rel = json_file.relative_to(loot_dir)
                    name = str(rel).replace("\\", "/")[:-5]
                    category_key = rel.parts[0] if rel.parts else ""
                    category = _CATEGORY_MAP.get(category_key, "other")
                    full_id = "%s:%s" % (ns_dir.name, name)
                    try:
                        data = json.loads(json_file.read_text("utf-8"))
                        yield {
                            "id": full_id,
                            "category": category,
                            "mod": ns_dir.name,
                            "drops": _extract_drops(data),
                            "source": source_label,
                        }
                    except (json.JSONDecodeError, OSError):
                        continue
    else:
        for modid, path, data in iter_data_files(jar_or_dir, LOOT_DIRS):
            parts = path.split("/")
            if len(parts) < 5:
                continue
            category = _CATEGORY_MAP.get(parts[3], "other")
            name = "/".join(parts[3:]).replace(".json", "")
            yield {
                "id": "%s:%s" % (modid, name),
                "category": category,
                "mod": modid,
                "drops": _extract_drops(data),
                "source": jar_or_dir[0]
                if isinstance(jar_or_dir, tuple)
                else jar_or_dir.name,
            }


def extract_loot(jars, vanilla_dir):
    seen = {}
    if vanilla_dir:
        for rec in _iter_loot_files(vanilla_dir, "vanilla"):
            seen[rec["id"]] = rec
    for jar in jars:
        for rec in _iter_loot_files(
            jar, jar[0] if isinstance(jar, tuple) else jar.name
        ):
            rid = rec["id"]
            if rid in seen:
                seen[rid]["source"] = (
                    "vanilla+jar" if seen[rid]["source"] == "vanilla" else "jar"
                )
            else:
                seen[rid] = rec
    return list(seen.values())


# ===========================================================================
# [pack_graph] additions: jar discovery (incl. nested jarjar), lang items,
# recipe graph, tiers, reward palettes, JSON output.
# ===========================================================================

_CAPABILITY = (
    "machine",
    "engine",
    "controller",
    "mechanism",
    "reactor",
    "generator",
    "altar",
    "pedestal",
    "catalyst",
    "spellbook",
    "grimoire",
    "codex",
    "sword",
    "pickaxe",
    "axe",
    "bow",
    "crossbow",
    "hammer",
    "staff",
    "wand",
    "scythe",
    "spear",
    "trident",
    "shield",
    "helmet",
    "chestplate",
    "leggings",
    "boots",
    "backpack",
    "jetpack",
    "totem",
    "relic",
    "amulet",
    "ring",
    "charm",
    "talisman",
    "processor",
    "monitor",
    "grid",
    "drive",
    "crafter",
    "autocrafter",
    "manager",
    "upgrade",
    "drill",
    "press",
)
_USABLES = (
    "furnace",
    "crusher",
    "grinder",
    "mixer",
    "smelter",
    "assembler",
    "workbench",
    "table",
    "chest",
    "barrel",
    "tank",
    "pipe",
    "conveyor",
    "belt",
    "motor",
    "pump",
    "battery",
    "lamp",
    "bucket",
    "boat",
    "cart",
    "saddle",
    "food",
    "stew",
    "soup",
    "pie",
    "bread",
    "card",
    "wrench",
    "transmitter",
    "relay",
    "detector",
    "cable",
    "exporter",
    "importer",
    "constructor",
    "destructor",
    "interface",
    "storage",
    "disk",
)
_MATERIALS = (
    "ingot",
    "gem",
    "crystal",
    "shard",
    "alloy",
    "essence",
    "core",
    "star",
    "heart",
    "nugget",
    "dust",
    "plate",
    "gear",
    "rod",
    "coil",
    "circuit",
    "capacitor",
    "cell",
    "canister",
    "part",
    "pattern",
    "housing",
    "casing",
    "raw",
    "seed",
    "sapling",
    "berry",
    "cloth",
    "sheet",
    "compound",
)
_JUNK_SUBSTR = (
    "music_disc",
    "spawn_egg",
    "_statue",
    "_banner",
    "_trophy",
    "terrarium",
    "floating_",
    "miniature",
    "_logo",
    "_hand",
    "_gui",
    "_in_hand",
    "_icon",
    "_placeholder",
    "command_block",
    "_xmas",
    "_christmas",
    "_halloween",
    "_easter",
    "_valentine",
    "_birthday",
    "_anniversary",
    "_spooky",
    "april_fools",
    "debug_",
    "test_",
    "unknown_",
    "guide",
    "_variant",
    "help",
)
_COLOURS = (
    "white",
    "orange",
    "magenta",
    "light_blue",
    "yellow",
    "lime",
    "pink",
    "gray",
    "light_gray",
    "cyan",
    "purple",
    "blue",
    "brown",
    "green",
    "red",
    "black",
)
MAX_TIER = 24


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
    """namespace -> {item_id: display_name} from item.*/block.* lang keys."""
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
                    # lang keys are the full ID with ':' written as '.'
                    rest = key.split(".", 1)[1].replace(":", "_")
                    bucket[rest.replace(".", ":", 1)] = value
    return out


def _token_match(short, markers):
    return any(re.search(r"(?:^|_)%s(?:_|$)" % re.escape(m), short) for m in markers)


def _is_junk(item_id):
    short = item_id.split(":", 1)[-1]
    if "." in short:
        return True
    low = short.lower()
    if any(s in low for s in _JUNK_SUBSTR):
        return True
    return low.split("_")[0] in _COLOURS


def build_palettes(items, tiers):
    palettes = {}
    for ns, ids in sorted(items.items()):
        buckets = {"capability": [], "usables": [], "materials": [], "rest": []}
        for it in ids:
            if _is_junk(it):
                continue
            short = it.split(":", 1)[-1].lower()
            if _token_match(short, _CAPABILITY):
                buckets["capability"].append(it)
            elif _token_match(short, _USABLES):
                buckets["usables"].append(it)
            elif _token_match(short, _MATERIALS):
                buckets["materials"].append(it)
            else:
                buckets["rest"].append(it)

        def tier_key(x):
            return (tiers.get(x, 99), x)

        for v in buckets.values():
            v.sort(key=tier_key)
        if any(buckets.values()):
            palettes[ns] = buckets
    return palettes


def build_graph(recipes, item_tags):
    """edges output -> resolved ingredient items; tiers; craftable set.

    Tier semantics: **earliest obtainable** — the cheapest crafting route from
    base materials. A recipe's cost is 1 + max over its ingredient SLOTS,
    where an item slot costs that item's tier and a TAG slot costs its
    EASIEST resolved member (tags are OR-alternatives — AutoQuestGen's "each
    tag group contributes its EASIEST member"). An item with several recipes
    takes the cheapest. Routes whose item ingredients are not themselves
    obtainable yet don't fire (a pure crafting cycle cannot bootstrap);
    routes whose tag ingredients are entirely unresolved count as tier 1
    (craftable from unknown base materials). [pack_graph]"""
    craft_edges = defaultdict(set)  # output -> union of resolved ingredients
    routes = defaultdict(list)  # output -> list of routes; route = list of slots
    had_ingredient = set()
    for r in recipes:
        out = r.get("result_item")
        if not out or ":" not in out or out.startswith(("fluid:", "tag:")):
            continue
        slots = []
        for ing in r["ingredients"]:
            had_ingredient.add(out)
            if ing["kind"] == "item":
                slots.append(("item", ing["value"]))
            else:
                members = {
                    i
                    for i in item_tags.get(ing["value"], set())
                    if not i.startswith("#")
                }
                if members:
                    slots.append(("tag", members))
                else:
                    slots.append(("unresolved", ing["value"]))
        if any(k != "unresolved" for k, _ in slots):
            routes[out].append(slots)
            for k, v in slots:
                if k == "item":
                    craft_edges[out].add(v)
                elif k == "tag":
                    craft_edges[out].update(v)
        elif out in had_ingredient:
            routes[out].append([("unresolved", None)])

    craftable = set(routes)

    base = set()
    for ings in craft_edges.values():
        base.update(ings)
    base -= set(routes)

    INF = MAX_TIER + 1
    depth = {b: 0 for b in base}
    changed = True
    rounds = 0
    while changed and rounds <= MAX_TIER + 2:
        changed = False
        rounds += 1
        for out, rts in routes.items():
            best = None
            for slots in rts:
                cand_ready = True
                worst = -1
                for kind, v in slots:
                    if kind == "unresolved":
                        continue  # contributes 0 (base unknowns)
                    if kind == "item":
                        if v not in depth:  # input not obtainable yet
                            cand_ready = False
                            break
                        worst = max(worst, depth[v])
                    else:  # tag: EASIEST member
                        ds = [depth[m] for m in v if m in depth]
                        if not ds:
                            cand_ready = False  # members unknown yet
                            break
                        worst = max(worst, min(ds))
                if not cand_ready:
                    continue
                cand = min(MAX_TIER, worst + 1)
                best = cand if best is None else min(best, cand)
            if best is not None and best < depth.get(out, INF):
                depth[out] = best
                changed = True

    tiers = {k: v for k, v in depth.items() if v <= MAX_TIER}
    return craft_edges, tiers, craftable, sorted(set(had_ingredient) - set(routes))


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
            mid = _toml_field(text, "modId") or re.search(r'(?m)^\s*modId\s*=\s*"([^"]+)"', text)
            if hasattr(mid, "group"):
                mid = mid.group(1)
            disp = _toml_field(text, "displayName")
            ver = _toml_field(text, "version")
            desc = _toml_field(text, "description")
            authors = _toml_field(text, "authors")
            homepage = _toml_field(text, "displayURL")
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


def scan(mods_dir: Path, dump_dir=None, vanilla_dir=None, include_loot=True):
    jars = _collect_jars(mods_dir)
    try:
        return _scan_into(jars, dump_dir, vanilla_dir, include_loot=include_loot)
    finally:
        for _label, zf in jars:
            try:
                zf.close()
            except Exception:
                pass


def _scan_into(jars, dump_dir, vanilla_dir, include_loot=True):
    installed = build_installed_modids(jars)
    items_lang = _lang_items(jars)

    raw_tags = extract_tags(jars, vanilla_dir)
    tags_map = resolve_nested(resolve_tags(raw_tags))
    item_tags = {}
    for (registry, full_id), ids in tags_map.items():
        if registry == "item":
            item_tags[full_id] = ids

    recipes = extract_recipes(jars, installed, dump_dir)
    loot = extract_loot(jars, vanilla_dir) if include_loot else []

    # item inventory: lang keys + every recipe output, grouped by each item's
    # own namespace (lang files may ship display names for other mods' items)
    items = defaultdict(set)
    for bucket in items_lang.values():
        for full_id in bucket:
            items[full_id.split(":", 1)[0]].add(full_id)
    for r in recipes:
        out = r.get("result_item")
        if out and ":" in out and not out.startswith(("fluid:", "tag:")):
            items[out.split(":", 1)[0]].add(out)

    edges, tiers, craftable, unresolved_base = build_graph(recipes, item_tags)

    # loot obtainability index: item -> loot sources
    obtainable = defaultdict(list)
    for rec in loot:
        for d in rec["drops"]:
            it = d["item"]
            if it.startswith("#"):
                for resolved in item_tags.get(it[1:], set()):
                    obtainable[resolved].append(rec["id"])
            else:
                obtainable[it].append(rec["id"])

    coverage = {
        "recipes_total": len(recipes),
        "recipes_by_source": dict(Counter(r["source"] for r in recipes)),
        "null_result": sum(1 for r in recipes if r.get("result_item") is None),
        "null_result_types": dict(
            Counter(
                r["type"] for r in recipes if r.get("result_item") is None
            ).most_common(15)
        ),
        "bad_json_files": BAD_JSON[0],
        "tags_resolved": len(item_tags),
        "unresolved_tags": [],
        "loot_tables": len(loot),
    }
    # tag refs still unresolved after resolve_nested
    unresolved = set()
    for (registry, full_id), ids in tags_map.items():
        for v in ids:
            if v.startswith("#"):
                unresolved.add(v[1:])
    coverage["unresolved_tags"] = sorted(unresolved)

    display_names = {}
    for ns, bucket in items_lang.items():
        display_names.update(bucket)

    mods = []
    mod_namespaces = []  # parallel: declared asset/data namespaces per jar
    for label, zf in jars:
        m = _extract_mod_metadata(label, zf)
        mods.append(m)
        nss = set()
        try:
            for name in zf.namelist():
                parts = name.split("/")
                if len(parts) >= 3 and parts[0] in ("assets", "data"):
                    ns = parts[1]
                    if ns:
                        nss.add(ns)
        except Exception:
            pass
        mod_namespaces.append(nss)

    items_out = {ns: sorted(v) for ns, v in items.items()}

    # recipe/graph stats per namespace for questline-worthiness heuristics
    rec_count_by_ns = defaultdict(int)
    processing_rec_by_ns = defaultdict(int)
    rec_types_by_ns = defaultdict(Counter)
    for r in recipes:
        ns = r.get("mod") or "unknown"
        rec_count_by_ns[ns] += 1
        rtype = str(r.get("type") or "")
        rec_types_by_ns[ns][rtype] += 1
        low = rtype.lower()
        is_processing = not (
            low.endswith(":crafting_shaped")
            or low.endswith(":crafting_shapeless")
            or low.endswith(":crafting_transmute")
            or low.endswith(":crafting_special")
            or low.endswith(":crafting_decorated_pot")
            or low == "crafting_shaped"
            or low == "crafting_shapeless"
            or low == "crafting_special"
            or low == "minecraft:smelting"
            or low == "minecraft:blasting"
            or low == "minecraft:smoking"
            or low == "minecraft:campfire_cooking"
            or low == "minecraft:stonecutting"
            or low == "minecraft:smithing_transform"
            or low == "minecraft:smithing_trim"
            or low.endswith(":stonecutting")
            or low.endswith(":smelting")
            or low.endswith(":blasting")
            or low.endswith(":smoking")
            or low.endswith(":campfire_cooking")
            or low.endswith(":smithing_transform")
            or low.endswith(":smithing_trim")
        )
        # Treat smelting/stonecutting/crafting as "simple"; everything else as processing-ish.
        if is_processing:
            processing_rec_by_ns[ns] += 1

    max_tier_by_ns = defaultdict(lambda: -1)
    for item, tv in tiers.items():
        if not isinstance(item, str) or ":" not in item:
            continue
        ns = item.split(":", 1)[0]
        try:
            tvn = int(tv)
        except Exception:
            continue
        if tvn > max_tier_by_ns[ns]:
            max_tier_by_ns[ns] = tvn

    craftable_count_by_ns = Counter()
    for out in edges.keys():
        if isinstance(out, str) and ":" in out:
            craftable_count_by_ns[out.split(":", 1)[0]] += 1

    def _questline_stats(item_nss):
        recipe_count = sum(rec_count_by_ns.get(ns, 0) for ns in item_nss)
        processing_count = sum(processing_rec_by_ns.get(ns, 0) for ns in item_nss)
        craftable_count = sum(craftable_count_by_ns.get(ns, 0) for ns in item_nss)
        max_tier = max((max_tier_by_ns.get(ns, -1) for ns in item_nss), default=-1)
        types = Counter()
        for ns in item_nss:
            types.update(rec_types_by_ns.get(ns, {}))
        # classify
        if recipe_count == 0:
            complexity = "none"
        elif processing_count >= 3 or max_tier >= 3 or recipe_count >= 20:
            # guard catalog-only: lots of recoloring/stonecutting-like entries but shallow/no real chain
            low_types = {k.lower() for k in types}
            catalog_like = bool(types) and all(
                ("recolor" in k or "stonecut" in k or "crafting" in k or "smelting" in k or "smithing" in k or "campfire" in k)
                for k in low_types
            )
            if catalog_like and processing_count == 0 and max_tier <= 2:
                complexity = "simple"
            else:
                complexity = "moderate" if (recipe_count >= 20 or processing_count >= 3 or max_tier >= 3) else "simple"
            if processing_count >= 10 or max_tier >= 5 or recipe_count >= 80:
                complexity = "complex"
        elif recipe_count >= 6:
            complexity = "simple"
        else:
            complexity = "trivial"
        questline_worthy = complexity in ("moderate", "complex")
        return {
            "recipe_count": recipe_count,
            "processing_recipe_count": processing_count,
            "craftable_item_count": craftable_count,
            "max_tier": max_tier,
            "recipe_types_top": [t for t, _c in types.most_common(3)],
            "questline_complexity": complexity,
            "questline_worthy": questline_worthy,
        }

    mod_metadata = {}
    for i, m in enumerate(mods):
        mid = (m.get("id") or "").strip()
        if not mid:
            continue
        entry = {k: v for k, v in m.items() if v not in ("", [], {}, None)}
        declared = mod_namespaces[i] if i < len(mod_namespaces) else set()
        # Namespace-aware content detection: modid namespace plus any declared
        # asset/data namespaces that actually have items in this pack.
        item_nss = []
        for ns in [mid, *sorted(declared)]:
            if ns == "minecraft":
                continue
            if ns in items_out and items_out[ns] and ns not in item_nss:
                item_nss.append(ns)
        item_count = sum(len(items_out[ns]) for ns in item_nss)
        if item_count:
            entry["item_count"] = item_count
            if len(item_nss) > 1 or (item_nss and item_nss[0] != mid):
                entry["item_namespaces"] = item_nss
            entry["content_mod"] = True
        jar = str(entry.get("jar") or "")
        is_junk = bool(jar) and (mid == jar or mid.lower().endswith(".jar"))
        if is_junk:
            entry["junk_jar"] = True
        # recipe/questline stats (namespace-aware)
        stats_nss = item_nss if item_nss else ([mid] if mid in rec_count_by_ns or mid in craftable_count_by_ns or mid in max_tier_by_ns else [])
        qstats = _questline_stats(stats_nss)
        entry.update(qstats)
        # keep mods[] entries in sync for JSON consumers
        for k in ("item_count", "item_namespaces", "content_mod", "junk_jar", "recipe_count", "processing_recipe_count", "craftable_item_count", "max_tier", "recipe_types_top", "questline_complexity", "questline_worthy"):
            if k in entry:
                m[k] = entry[k]
        prev = mod_metadata.get(mid)
        if prev is None or len(entry.get("description", "")) > len(prev.get("description", "")):
            # merge: keep any non-empty fields from prev that entry lacks
            if prev:
                for k, v in prev.items():
                    if k not in entry and v not in ("", [], {}, None):
                        entry[k] = v
            mod_metadata[mid] = entry
        else:
            # fill missing fields
            for k, v in entry.items():
                if k not in prev and v not in ("", [], {}, None):
                    prev[k] = v
            # upgrade content flags/count if this jar contributed items
            if item_count and not prev.get("item_count"):
                prev["item_count"] = item_count
                prev["content_mod"] = True
                if len(item_nss) > 1 or (item_nss and item_nss[0] != mid):
                    prev["item_namespaces"] = item_nss

    return {
        "mods": mods,
        "mod_metadata": mod_metadata,
        "items": items_out,
        "display_names": display_names,
        "tags": {
            "%s:%s" % (registry, full_id): sorted(v)
            for (registry, full_id), v in tags_map.items()
        },
        "edges": {o: sorted(e) for o, e in edges.items()},
        "tiers": dict(tiers),
        "craftable": sorted(craftable),
        "unresolved_ingredient_recipes": sorted(unresolved_base),
        "palettes": build_palettes(items_out, tiers),
        "recipes": [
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
        ],
        "loot": [
            {
                "id": l["id"],
                "category": l["category"],
                "mod": l["mod"],
                "drops": l["drops"],
            }
            for l in loot
        ],
        "obtainable_from_loot": {k: sorted(set(v)) for k, v in obtainable.items()},
        "coverage": coverage,
    }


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


def _is_junk_mod(entry: dict) -> bool:
    mid = str(entry.get("id") or "")
    jar = str(entry.get("jar") or "")
    if entry.get("junk_jar"):
        return True
    return bool(jar) and (mid == jar or mid.lower().endswith(".jar"))


def _is_library_like(entry: dict) -> bool:
    """Conservative heuristic for non-content support mods."""
    hay = " ".join(
        str(entry.get(k) or "")
        for k in ("id", "name", "jar")
    ).lower()
    tokens = ("lib", "library", "api", "core", "common", "framework", "mixin", "connector", "compat")
    return any(tok in hay for tok in tokens)


def classify_mod_context_scope(entry: dict) -> str:
    """Return the narrowest scope this mod belongs to: questline|content|relevant|all."""
    if entry.get("content_mod") or int(entry.get("item_count") or 0) > 0:
        if entry.get("questline_worthy"):
            return "questline"
        return "content"
    if _is_junk_mod(entry):
        return "all"
    has_desc = bool(str(entry.get("description") or "").strip())
    if has_desc and not _is_library_like(entry):
        return "relevant"
    return "all"


def render_mod_context(data: dict, scope: str = "content") -> str:
    """Render a compact agent-readable Markdown summary of scanned mods."""
    scope = (scope or "content").lower()
    if scope not in ("questline", "content", "relevant", "all"):
        scope = "content"
    mod_metadata = data.get("mod_metadata") or {}
    items = data.get("items") or {}
    # Build entries from mod_metadata; fall back to mods list.
    entries = []
    seen = set()
    for mid, m in sorted(mod_metadata.items(), key=lambda kv: (str(kv[1].get("name") or kv[0]).lower(), kv[0])):
        seen.add(mid)
        entries.append(m)
    # include mods list entries not present in mod_metadata (rare)
    for m in data.get("mods") or []:
        mid = (m.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        entries.append(m)

    def in_scope(entry: dict) -> bool:
        level = classify_mod_context_scope(entry)
        if scope == "all":
            return True
        if scope == "relevant":
            return level in ("questline", "content", "relevant")
        if scope == "content":
            return level in ("questline", "content")
        return level == "questline"  # questline scope

    scoped = [m for m in entries if in_scope(m)]
    hidden = [m for m in entries if not in_scope(m)]
    junk_hidden = [m for m in hidden if _is_junk_mod(m)]
    other_hidden = [m for m in hidden if not _is_junk_mod(m)]

    extra_namespaces = sorted(
        ns for ns in items.keys()
        if ns not in seen and ns not in ("minecraft",) and len(items.get(ns) or []) > 0
    )

    lines = []
    lines.append("# Mod context")
    lines.append("")
    total = len(entries)
    with_desc = sum(1 for m in entries if (m.get("description") or "").strip())
    content_total = sum(1 for m in entries if classify_mod_context_scope(m) in ("questline", "content"))
    questline_total = sum(1 for m in entries if classify_mod_context_scope(m) == "questline")
    lines.append(
        "Scanned %d mods (%d with descriptions, %d with questable items, %d questline-worthy). Showing %d mods (scope: %s)."
        % (total, with_desc, content_total, questline_total, len(scoped), scope)
    )
    lines.append("")
    pw_section = data.get("packwiz") or {}
    if pw_section.get("unresolved"):
        lines.append(
            "**Partial scan:** %d packwiz mod(s) could not be downloaded and are missing below: %s."
            % (len(pw_section["unresolved"]), ", ".join(u["filename"] for u in pw_section["unresolved"]))
        )
        lines.append("")
    lines.append("Use this to understand what each mod adds before writing chapter intros, quest descriptions, and reward palettes.")
    if scope != "all":
        lines.append("Non-questable/support mods are collapsed below to reduce noise; use `--context-scope all` for full metadata.")
    lines.append("")

    def render_entry(m: dict):
        mid = str(m.get("id") or m.get("jar") or "unknown")
        name = str(m.get("name") or mid)
        ver = str(m.get("version") or "").strip()
        desc = str(m.get("description") or "").strip()
        authors = m.get("authors") or []
        if isinstance(authors, str):
            authors = [authors]
        homepage = str(m.get("homepage") or "").strip()
        sources = str(m.get("sources") or "").strip()
        issues = str(m.get("issues") or "").strip()
        depends = m.get("depends") or []
        if isinstance(depends, str):
            depends = [depends]
        item_count = m.get("item_count")
        jar = str(m.get("jar") or "").strip()

        heading = "## %s (`%s`)" % (name, mid) if name != mid else "## `%s`" % mid
        lines.append(heading)
        lines.append("")
        facts = []
        if ver:
            facts.append("- Version: %s" % ver)
        if item_count:
            facts.append("- Items in pack: %s" % item_count)
        elif mid in items:
            facts.append("- Items in pack: %s" % len(items[mid]))
        rc = m.get("recipe_count")
        if rc is not None:
            prc = int(m.get("processing_recipe_count") or 0)
            mt = m.get("max_tier")
            ql = str(m.get("questline_complexity") or "")
            bits = ["%d recipes" % int(rc)]
            if prc:
                bits.append("%d processing" % prc)
            if isinstance(mt, int) and mt >= 0:
                bits.append("max tier %d" % mt)
            label = " (%s)" % ql if ql else ""
            facts.append("- Recipe profile: %s%s" % (", ".join(bits), label))
        if authors:
            facts.append("- Authors: %s" % ", ".join(str(a) for a in authors[:8]))
        if homepage:
            facts.append("- Homepage: %s" % homepage)
        if sources:
            facts.append("- Sources: %s" % sources)
        if issues:
            facts.append("- Issues: %s" % issues)
        if depends:
            deps = ", ".join(str(d) for d in depends[:12])
            if len(depends) > 12:
                deps += ", ..."
            facts.append("- Depends: %s" % deps)
        pwz_info = m.get("packwiz")
        if pwz_info:
            bits = ["side %s" % pwz_info.get("side", "both"), "source %s" % pwz_info.get("source", "?")]
            if pwz_info.get("optional"):
                bits.append("OPTIONAL (players may disable it - don't hard-require its items)")
            facts.append("- Packwiz: %s" % ", ".join(bits))
        if jar:
            facts.append("- Jar: `%s`" % jar)
        if facts:
            lines.extend(facts)
            lines.append("")
        if desc:
            lines.append(desc)
            lines.append("")
        elif scope == "all":
            lines.append("_No description metadata found in jar._")
            lines.append("")

    for m in scoped:
        render_entry(m)

    if other_hidden:
        if scope == "questline":
            lines.append("## Other installed mods (not questline-worthy / no direct questable items)")
            lines.append("")
            lines.append("Collapsed to reduce noise (no/low-complexity recipes, libraries/integrations/client/support mods, or no detectable item namespace).")
        else:
            lines.append("## Other installed mods (no direct questable items)")
            lines.append("")
            lines.append("Collapsed to reduce noise (libraries/integrations/client/support mods, or no detectable item namespace).")
        lines.append("")
        for m in other_hidden:
            mid = str(m.get("id") or m.get("jar") or "unknown")
            name = str(m.get("name") or mid)
            desc = str(m.get("description") or "").strip()
            reason = ""
            if m.get("content_mod"):
                ql = str(m.get("questline_complexity") or "")
                rc = int(m.get("recipe_count") or 0)
                prc = int(m.get("processing_recipe_count") or 0)
                mt = m.get("max_tier")
                parts = [ql or "simple", "%d recipes" % rc]
                if prc:
                    parts.append("%d processing" % prc)
                if isinstance(mt, int) and mt >= 0:
                    parts.append("max tier %d" % mt)
                reason = "; ".join(parts)
            elif _is_junk_mod(m):
                reason = "junk jar"
            elif not m.get("description"):
                reason = "no description/items"
            else:
                reason = "no questable items"
            if desc:
                desc = " ".join(desc.split())
                if len(desc) > 120:
                    desc = desc[:117].rstrip() + "..."
                lines.append("- **%s** (`%s`) [%s]: %s" % (name, mid, reason, desc))
            else:
                lines.append("- **%s** (`%s`) [%s]" % (name, mid, reason))
        lines.append("")

    if junk_hidden:
        lines.append("## Omitted library/junk jar entries")
        lines.append("")
        lines.append("Skipped %d jar-name/nested library entries with no useful quest context." % len(junk_hidden))
        lines.append("")

    if extra_namespaces:
        lines.append("## Other item namespaces")
        lines.append("")
        lines.append("These namespaces appear in scanned items but have no mod jar metadata entry:")
        lines.append("")
        for ns in extra_namespaces:
            lines.append("- `%s` (%d items)" % (ns, len(items.get(ns) or [])))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def annotate_packwiz(data: dict, manifest: dict) -> None:
    """Attach packwiz side/optional/source to each scanned mod, joined on the
    jar filename (`mods[].jar` == the metafile's resolved `filename`)."""
    by_file = {m["filename"]: m for m in manifest["mods"] if m.get("filename")}
    tag_keys = ("side", "optional", "source", "project_id")
    entries = list(data.get("mods") or []) + list((data.get("mod_metadata") or {}).values())
    for e in entries:
        m = by_file.get(e.get("jar"))
        if m:
            e["packwiz"] = {k: m[k] for k in tag_keys}


def _default_context_out(graph_out: Path) -> Path:
    """Default mod-context path next to the graph output."""
    name = graph_out.name
    if name.endswith(".json"):
        name = name[: -len(".json")] + ".mods.md"
    else:
        name = name + ".mods.md"
    return graph_out.with_name(name)


def _default_out(root: Path) -> Path:
    """Default output path: next to the pack, not in the caller's CWD."""
    if root.name == "mods":
        return root.parent / "quest_graph.json"
    return root / "quest_graph.json"


def main():
    ap = argparse.ArgumentParser(description="Scan a modpack for quest authoring data")
    ap.add_argument("target", help="mods folder or instance directory")
    ap.add_argument(
        "-o",
        "--out",
        default=None,
        help="output JSON path (default: <target>/quest_graph.json, or the "
        "mods folder's parent when the target is a mods/ directory)",
    )
    ap.add_argument(
        "--dump", default=None, help="KubeJS dumps/ directory (authoritative recipes)"
    )
    ap.add_argument(
        "--vanilla-dir", default=None, help="unpacked vanilla mcmeta data dir"
    )
    ap.add_argument("--no-loot", action="store_true", help="skip loot table extraction")
    ap.add_argument(
        "--context-out",
        default=None,
        help="mod context Markdown path (default: <graph>.mods.md next to the graph). Use '-' to disable.",
    )
    ap.add_argument(
        "--context-scope",
        choices=["questline", "content", "relevant", "all"],
        default="content",
        help="which mods to render as full sections in the context sidecar: content (mods with questable items, default), questline (content mods with non-trivial progression/recipes), relevant (content + described non-library mods), or all",
    )
    ap.add_argument(
        "--no-context",
        action="store_true",
        help="do not write the mod context Markdown sidecar",
    )
    pw = ap.add_argument_group(
        "packwiz packs",
        "a target containing pack.toml is staged into an instance first "
        "(needs Java + the packwiz CLI; see references/packwiz.md)",
    )
    pw.add_argument("--side", choices=["both", "client", "server"], default="both",
                    help="packwiz: which side's mods to install and scan (default: both)")
    pw.add_argument("--stage", default=None,
                    help="packwiz: stage dir (default: ~/.cache/questgen/stage/<pack>-<hash>, outside the pack)")
    pw.add_argument("--installer-jar", default=None, help="packwiz: path to packwiz-installer-bootstrap.jar")
    pw.add_argument("--fetch-installer", action="store_true",
                    help="packwiz: download the pinned installer bootstrap jar if it is missing")
    pw.add_argument("--packwiz", default=None, help="packwiz: path to the packwiz CLI")
    pw.add_argument("--reuse-stage", action="store_true",
                    help="packwiz: skip downloads and rescan the existing stage")
    args = ap.parse_args()

    root = Path(args.target)
    packwiz_manifest = None
    pack_root = None
    stage_dir = None
    if root.is_dir() or root.name == "pack.toml":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import packwiz_resolve as pwz

        pack_root = pwz.find_pack_root(root, search_up=0)
    if pack_root:
        try:
            packwiz_manifest = pwz.stage_pack(
                pack_root, args.side, args.stage, args.installer_jar,
                args.fetch_installer, args.packwiz, args.reuse_stage,
            )
        except pwz.PackwizError as e:
            print("error: %s" % e, file=sys.stderr)
            sys.exit(2)
        stage_dir = Path(packwiz_manifest["stage"])
        print(
            "packwiz pack %r staged at %s (%s)"
            % (
                packwiz_manifest["pack"]["name"],
                packwiz_manifest["instance"],
                ", ".join("%d %s" % (n, k) for k, n in sorted(pwz.summarize(packwiz_manifest).items())),
            ),
            file=sys.stderr,
        )
        for u in packwiz_manifest["unresolved"]:
            print("warning: mod %s was not downloaded (%s) - its recipes/items are "
                  "missing from this graph; download it manually from %s"
                  % (u["filename"], u["reason"], u["url"]), file=sys.stderr)
        mods_dir = Path(packwiz_manifest["instance"]) / "mods"
        game_roots = [pack_root, Path(packwiz_manifest["instance"])]
    else:
        game_roots = [root, root / "minecraft", root / ".minecraft"]
        for cand in (root, root / "minecraft", root / ".minecraft"):
            if (cand / "mods").is_dir():
                mods_dir = cand / "mods"
                break
        else:
            mods_dir = root

    if not list(mods_dir.glob("*.jar")):
        print(
            "warning: no .jar files found in %r - check the target path" % mods_dir,
            file=sys.stderr,
        )

    # Loud warning: KubeJS-scripted packs change recipes, and a jar-only scan
    # can't see script-added/removed recipes. Surface a dump if one exists.
    if not args.dump:
        kjs_roots = [c / "kubejs" for c in game_roots]
        dumps = [
            k / "dumps"
            for k in kjs_roots
            if (k / "dumps").is_dir() and any((k / "dumps").glob("recipes_*.json"))
        ]
        scripts = [
            k / "server_scripts"
            for k in kjs_roots
            if (k / "server_scripts").is_dir()
            and any((k / "server_scripts").rglob("*.js"))
        ]
        if dumps:
            print(
                "warning: KubeJS recipe dump found at %s - pass --dump %s to make "
                "the recipe graph authoritative" % (dumps[0], dumps[0]),
                file=sys.stderr,
            )
        elif scripts:
            print(
                "warning: KubeJS scripts found in %s but no --dump given - "
                "script-added/removed recipes are NOT reflected in this graph. "
                "Install the skill's zz_recipe_dump.js into server_scripts/, "
                "launch the game once, then rerun with --dump %s"
                % (scripts[0], (scripts[0].parent / "dumps")),
                file=sys.stderr,
            )

    if args.out:
        out_path = Path(args.out)
    elif stage_dir:
        # never inside the pack: the next `packwiz refresh` would index and ship it
        out_path = stage_dir / "quest_graph.json"
    else:
        out_path = _default_out(root)
    if pack_root and pack_root in out_path.resolve().parents:
        print(
            "warning: %s is inside the packwiz pack - `packwiz refresh` would index "
            "and ship it; add it to .packwizignore or write it elsewhere" % out_path,
            file=sys.stderr,
        )
    data = scan(
        mods_dir,
        Path(args.dump) if args.dump else None,
        Path(args.vanilla_dir) if args.vanilla_dir else None,
        include_loot=not args.no_loot,
    )
    data["questlog_schema"] = extract_questlog_schema(mods_dir, data.get("mods"))
    qs = data["questlog_schema"]
    if packwiz_manifest:
        data["packwiz"] = pwz.graph_section(packwiz_manifest)
        annotate_packwiz(data, packwiz_manifest)
    if not qs.get("jar"):
        unresolved_names = " ".join(u["filename"].lower() for u in (packwiz_manifest or {}).get("unresolved", []))
        print(
            "warning: the Questlog mod is not among the scanned mods%s - quest "
            "definitions will not load in this pack"
            % (" (a Questlog jar is listed as unresolved)" if "questlog" in unresolved_names else ""),
            file=sys.stderr,
        )
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))

    context_path = None
    if not args.no_context and args.context_out != "-":
        context_path = Path(args.context_out) if args.context_out else _default_context_out(out_path)
        context_path.write_text(render_mod_context(data, scope=args.context_scope), encoding="utf-8")

    c = data["coverage"]
    print("pack graph -> %s" % out_path)
    if context_path:
        all_mods = data.get("mods") or []
        desc_mods = sum(1 for m in all_mods if (m.get("description") or "").strip())
        content_mods = sum(1 for m in all_mods if m.get("content_mod"))
        print(
            "  mod context -> %s (scope=%s, %d mods total, %d content, %d with descriptions)"
            % (context_path, args.context_scope, len(all_mods), content_mods, desc_mods)
        )
    if qs.get("jar"):
        print(
            "  questlog mod: %s (v%s) | objective types: %d | reward types: %d"
            % (
                qs["jar"],
                qs.get("version") or "?",
                len(qs["objective_types"]),
                len(qs["reward_types"]),
            )
        )
    print(
        "  mods: %d | items: %d | recipes: %d (%s) | edges: %d | palettes: %d"
        % (
            len(data["mods"]),
            sum(len(v) for v in data["items"].values()),
            c["recipes_total"],
            c["recipes_by_source"],
            len(data["edges"]),
            len(data["palettes"]),
        )
    )
    print(
        "  null-result recipes: %d | bad json files: %d | loot tables: %d"
        % (c["null_result"], c["bad_json_files"], c["loot_tables"])
    )
    if c["unresolved_tags"]:
        print(
            "  unresolved tags: %d (pass --vanilla-dir to resolve #minecraft: tags)"
            % len(c["unresolved_tags"])
        )


if __name__ == "__main__":
    main()
