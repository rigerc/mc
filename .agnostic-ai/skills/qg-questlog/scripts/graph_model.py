#!/usr/bin/env python3
"""Source-neutral quest graph model: build edges, tiers, palettes and mod stats.

Both sources (`jei_source.py` for a JEI export, `jar_source.py` for the offline
jar scan) fill a `Model`; `assemble_graph()` turns it into the quest_graph.json
dict that discover.py, palette.py, validate.py and render_book.py read.

Node ids
  items    `ns:path`                    (registry items; JEI export or lang keys)
  fluids   `fluid:ns:path`              (JEI export only; source fluids)
Fluids are ordinary graph nodes: they appear in `edges`, `tiers` and recipe
ingredients/outputs, so Tinkers melting -> casting chains connect through
`fluid:tconstruct:molten_iron`. They are NOT in `items` (never quest items).

Recipe record (`Model.recipes[]`), a superset of the jar-era shape
  id, type, mod, result_item, result_count, ingredients[{kind,value,...}],
  source, conditions_met                          (legacy keys, always present)
  category, outputs[{kind,value,count|amount}], machines, extra_machines,
  fluids_in, fluids_out, slots, also_via          (JEI recipes only)
Ingredient kinds: item | tag | fluid | any_of (value = a short string label,
`options` = capped member list, `total` = real size). Every non-item kind is
treated as an OR group: a recipe slot costs the EASIEST member's tier.
"""

import re
from collections import defaultdict, Counter
from dataclasses import dataclass, field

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


def _token_match(short, markers):
    return any(re.search(r"(?:^|_)%s(?:_|$)" % re.escape(m), short) for m in markers)


# Dye order used to pick the DEFAULT variant of a colour family.
_DYE_ORDER = (
    "white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
    "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black",
)
_COLOUR_PREFIXES = sorted(_DYE_ORDER, key=lambda c: -len(c))


def colour_split(item_id):
    """(colour, stem) for `ns:<colour>_<stem>`; (None, short) otherwise.
    Compound names (light_blue) win over their first word."""
    short = item_id.split(":", 1)[-1].lower()
    for c in _COLOUR_PREFIXES:
        if short.startswith(c + "_") and len(short) > len(c) + 1:
            return c, short[len(c) + 1 :]
    return None, short


def colour_defaults(item_ids):
    """Ids that are the default (first dye order) colour variant of their
    family (namespace + stem). A family with one colour member keeps it, so
    create:white_sail / minecraft:red_sandstone stay; the other colours of a
    family (create:black_sail ...) are the junk variants."""
    best = {}
    for it in item_ids:
        c, stem = colour_split(it)
        if c is None:
            continue
        key = (it.split(":", 1)[0], stem)
        rank = _DYE_ORDER.index(c)
        if key not in best or rank < best[key][0]:
            best[key] = (rank, it)
    return {v[1] for v in best.values()}


def _is_junk(item_id):
    """Name-based junk, excluding colour variants (see colour_defaults)."""
    short = item_id.split(":", 1)[-1]
    if "." in short:
        return True
    low = short.lower()
    return any(s in low for s in _JUNK_SUBSTR)


def build_palettes(items, tiers, machines=()):
    """Per-namespace reward palettes. `machines` (graph machines keys: JEI
    catalysts) always count as capability, as do tools/controllers by name.
    Colour variants are dropped except each family's default colour."""
    machines = set(machines)
    palettes = {}
    for ns, ids in sorted(items.items()):
        buckets = {"capability": [], "usables": [], "materials": [], "rest": []}
        keep_colour = colour_defaults(ids)
        for it in ids:
            if _is_junk(it):
                continue
            if colour_split(it)[0] and it not in keep_colour:
                continue
            short = it.split(":", 1)[-1].lower()
            if it in machines or _token_match(short, _CAPABILITY):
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


# ===========================================================================
# Model
# ===========================================================================


@dataclass
class Model:
    source: str = "jar"  # "jei" | "jar"
    items: dict = field(default_factory=dict)  # ns -> sorted item ids
    display_names: dict = field(default_factory=dict)  # item/fluid id -> name
    item_tags: dict = field(default_factory=dict)  # tag id -> set of item ids
    tags_out: dict = field(default_factory=dict)  # "registry:id" -> sorted ids
    fluids: dict = field(default_factory=dict)  # "fluid:ns:id" -> {name, mod, tags}
    recipes: list = field(default_factory=list)
    loot: list = field(default_factory=list)
    obtainable_from_loot: dict = field(default_factory=dict)
    world_sources: dict = field(default_factory=dict)  # item -> [{category, ...}]
    seeds: set = field(default_factory=set)  # nodes obtainable from the world (tier 0)
    categories: dict = field(default_factory=dict)  # uid -> {title, kind, ...}
    machines: dict = field(default_factory=dict)  # machine item -> [category uid]
    info: dict = field(default_factory=dict)
    hidden_items: list = field(default_factory=list)  # registry items with no creative tab
    coverage: dict = field(default_factory=dict)
    ownership: str = "jar"  # "namespace" (registry) | "jar" (declared jar namespaces)
    extra: dict = field(default_factory=dict)  # copied verbatim into the graph


# ===========================================================================
# Category classification (JEI source)
# ===========================================================================
# production: recipes that make something from something; they become routes
#             in the graph (edges, tiers, craftable).
# display:    JEI shows them but they do not produce progression items: repair
#             and enchant combinations, tag member listings, fuel values,
#             breeding, modifier previews, info pages. Never routes.
# world:      JEI Resources / JEI Ores pages: where an item exists in the
#             world (ore generation, mob drops, plant drops, villager trades,
#             dungeon chests). They become `world_sources`, not recipes.
# A category that matches nothing here defaults to production and is listed in
# coverage.unclassified_categories so the table can be extended.
CATEGORY_KIND = {
    # display-only
    "jei:information": "display",
    "minecraft:anvil": "display",  # repair / rename / combine
    "minecraft:grindstone": "display",
    "minecraft:fuel": "display",
    "minecraft:compostable": "display",
    "jeed:effect_info": "display",
    "justenoughprofessions:professions": "display",
    "jeresources:enchantment": "display",
    "betterend:anvil": "display",
    "create:mystery_conversion": "display",  # hidden cosmetic conversions
    "createbigcannons:incomplete_cannon_blocks": "display",
    "createaddition:liquid_burning": "display",  # fuel values
    "oritech:fuel_generator": "display",
    "oritech:bio_generator": "display",
    "oritech:lava_generator": "display",
    "oritech:steam_engine": "display",
    "oritech:reactor": "display",
    "oritech:tainted_refinery_bonuses": "display",
    "tconstruct:modifiers": "display",  # modifier previews on tools
    "tconstruct:tool_modification": "display",
    "tconstruct:materials": "display",
    "tconstruct:worktable": "display",
    "tconstruct:fuel": "display",
    # world sources
    "jeresources:worldgen": "world",
    "jeresources:mob": "world",
    "jeresources:plant": "world",
    "jeresources:villager": "world",
    "jeresources:dungeon": "world",
    "jei_ores:ore": "world",
    "jei_ores:geode": "world",
    # production (explicit: reviewed against a real pack's export)
    "minecraft:crafting": "production",
    "minecraft:smelting": "production",
    "minecraft:blasting": "production",
    "minecraft:smoking": "production",
    "minecraft:campfire_cooking": "production",
    "minecraft:stonecutting": "production",
    "minecraft:smithing": "production",
    "minecraft:brewing": "production",
    "create:automatic_brewing": "production",  # potion fluids: not a vanilla brewing twin
    "create_dragons_plus:automated_coloring": "production",  # needs dye fluid
    "create:block_cutting": "production",
    "create:crushing": "production",
    "create:deploying": "production",
    "create:draining": "production",
    "create:fan_blasting": "production",
    "create:fan_dragon_breathing": "production",
    "create:fan_enriched": "production",
    "create:fan_freezing": "production",
    "create:fan_haunting": "production",
    "create:fan_sanding": "production",
    "create:fan_seething": "production",
    "create:fan_smoking": "production",
    "create:fan_washing": "production",
    "create:item_application": "production",
    "create:mechanical_crafting": "production",
    "create:milling": "production",
    "create:mixing": "production",
    "create:packing": "production",
    "create:pressing": "production",
    "create:sandpaper_polishing": "production",
    "create:sawing": "production",
    "create:sequenced_assembly": "production",
    "create:spout_filling": "production",
    "tconstruct:alloy": "production",
    "tconstruct:casting_basin": "production",
    "tconstruct:casting_table": "production",
    "tconstruct:entity_melting": "production",
    "tconstruct:foundry": "production",
    "tconstruct:melting": "production",
    "tconstruct:molding": "production",
    "tconstruct:part_builder": "production",
    "tconstruct:severing": "production",
    "tconstruct:tool_recipes": "production",
    "farmersdelight:cooking": "production",
    "farmersdelight:cutting": "production",
}
# Prefix rules, checked when the uid is not in CATEGORY_KIND.
CATEGORY_PREFIX_KIND = (
    ("minecraft:tag_recipes/", "display"),  # block/item/fluid tag member lists
    ("justenoughbreeding:", "display"),
    ("jeresources:", "world"),
)
# Duplicate production categories: Create's automatic (mechanical crafter /
# basin / deployer) versions of recipes that already exist elsewhere. They are
# merged into the matching base recipe as an extra machine (`also_via`); a
# recipe with no base twin is kept as its own production recipe.
CATEGORY_DUPLICATE_OF = {
    "create:automatic_shaped": "minecraft:crafting",
    "create:automatic_shapeless": "minecraft:crafting",
    "create:automatic_packing": "minecraft:crafting",
    "createthrusters:thruster_smelting": "minecraft:smelting",
    "createthrusters:thruster_smoking": "minecraft:smoking",
    "createthrusters:thruster_haunting": "create:fan_haunting",
}
# Categories listing more than this many distinct catalysts are not "a machine"
# (Tinkers tool lists, crafting-capable storage items): kept only as a count.
MAX_CATEGORY_MACHINES = 40
# Recipe slots with more than this many untagged alternatives become `any_of`
# with the first N options kept (and the real size in `total`).
ANY_OF_CAP = 32


def classify_category(uid: str):
    """(kind, known): kind in production|display|world; known False when the
    uid is not in the table (defaults to production)."""
    kind = CATEGORY_KIND.get(uid)
    if kind:
        return kind, True
    for prefix, k in CATEGORY_PREFIX_KIND:
        if uid.startswith(prefix):
            return k, True
    return "production", uid in CATEGORY_DUPLICATE_OF



def _node_members(ing, item_tags):
    """('item', id) | ('or', set) | ('unresolved', value) for one ingredient."""
    kind = ing["kind"]
    if kind in ("item", "fluid"):
        return ("item", ing["value"])
    if kind == "any_of":
        members = {m for m in ing.get("options") or [] if m}
        return ("or", members) if members else ("unresolved", ing["value"])
    members = {i for i in item_tags.get(ing["value"], set()) if not i.startswith("#")}
    if not members:
        members = {m for m in ing.get("options") or [] if m}
    return ("or", members) if members else ("unresolved", ing["value"])


def _outputs_of(r):
    outs = r.get("outputs")
    if outs is None:
        out = r.get("result_item")
        if not out or out.startswith("fluid:"):
            return []
        return [out]
    result = []
    for o in outs:
        v = o.get("value")
        if o.get("kind") in ("item", "fluid") and v:
            result.append(v)
    return result


def build_graph(recipes, item_tags, seeds=()):
    """edges output -> resolved ingredient nodes; tiers; craftable set.

    Tier semantics: **earliest obtainable** - the cheapest crafting route from
    base materials. A recipe's cost is 1 + max over its ingredient SLOTS, where
    an item/fluid slot costs that node's tier and a tag / any_of slot costs its
    EASIEST resolved member (OR alternatives, never AND). A node with several
    routes takes the cheapest; a recipe with several outputs (all OUTPUT slots
    of a JEI recipe) gives each output the same cost. Routes whose inputs are
    not obtainable yet do not fire, so a pure crafting cycle cannot bootstrap;
    routes whose OR slots are entirely unresolved count as tier 1 (craftable
    from unknown base materials). `seeds` (world-obtainable nodes) start at
    tier 0. Recipe machines are reported separately (`machines`), not costed.
    [pack_graph]"""
    craft_edges = defaultdict(set)  # output -> union of resolved ingredients
    routes = []  # (outputs, slots)
    routed = set()
    had_ingredient = set()
    for r in recipes:
        outs = [o for o in _outputs_of(r) if ":" in o and not o.startswith("tag:")]
        if not outs:
            continue
        slots = []
        for ing in r["ingredients"]:
            had_ingredient.update(outs)
            slots.append(_node_members(ing, item_tags))
        if any(k != "unresolved" for k, _ in slots):
            routes.append((outs, slots))
            routed.update(outs)
            for out in outs:
                for k, v in slots:
                    if k == "item":
                        craft_edges[out].add(v)
                    elif k == "or":
                        craft_edges[out].update(v)
        elif any(o in had_ingredient for o in outs):
            routes.append((outs, [("unresolved", None)]))
            routed.update(outs)

    craftable = {o for o in routed if not o.startswith("fluid:")}

    base = set()
    for ings in craft_edges.values():
        base.update(ings)
    base -= routed

    INF = MAX_TIER + 1
    depth = {b: 0 for b in base}
    depth.update({s: 0 for s in seeds})
    changed = True
    rounds = 0
    while changed and rounds <= MAX_TIER + 2:
        changed = False
        rounds += 1
        for outs, slots in routes:
            ready = True
            worst = -1
            for kind, v in slots:
                if kind == "unresolved":
                    continue  # contributes 0 (base unknowns)
                if kind == "item":
                    d = depth.get(v)
                    if d is None:  # input not obtainable yet
                        ready = False
                        break
                    if d > worst:
                        worst = d
                else:  # OR group: EASIEST member
                    best_m = None
                    for m in v:
                        d = depth.get(m)
                        if d is not None and (best_m is None or d < best_m):
                            best_m = d
                            if d == 0:
                                break
                    if best_m is None:
                        ready = False  # members unknown yet
                        break
                    if best_m > worst:
                        worst = best_m
            if not ready:
                continue
            cand = min(MAX_TIER, worst + 1)
            for out in outs:
                if cand < depth.get(out, INF):
                    depth[out] = cand
                    changed = True

    tiers = {k: v for k, v in depth.items() if v <= MAX_TIER}
    return craft_edges, tiers, craftable, sorted(had_ingredient - routed)



# ===========================================================================
# progression tiers (craft depth + machine / heat / dimension gates)
# ===========================================================================
# `tiers` stays the pure craft depth. `progression_tier` answers "when can a
# player realistically have this":
#
#   item = min over routes of max(ingredient tier + 1, machine gate, heat gate)
#
# * machine gate: a JEI category lists the machines that run it (catalysts).
#   Any ONE of them is enough (OR), so the gate is the cheapest machine's own
#   progression tier. A machine that is the recipe's own output is ignored
#   (no self-gating); a machine that is never obtainable in the graph does not
#   gate. BASELINE_MACHINES (crafting table, furnace ...) are tier 0 so hand
#   crafting is never gated.
# * heat gate: RENDER_ONLY machines the exporter flagged (`extra_machines`,
#   e.g. create:blaze_burner on heated mixing) are AND requirements: the recipe
#   needs them on top of the category machine. The export carries no heat
#   level, so superheated (blaze cake) is not distinguished from heated.
# * dimension floor: a node whose ONLY known sources (JER/JEI Ores biomes and
#   spawn-egg sources, loot table ids) are nether- or end-flavoured starts at
#   NETHER_FLOOR / END_FLOOR instead of 0. Any other or unclassifiable source
#   keeps it at 0, and sources with no data (bare worldgen/dungeon pages)
#   are no evidence either way.
# The fixpoint only ever fires a route once its machine and ingredients are
# obtainable, so machine<->recipe cycles cannot bootstrap; items a cycle leaves
# unresolved fall back to their craft depth (progression_gate.cycle = true).

BASELINE_MACHINES = frozenset({
    "minecraft:crafting_table", "minecraft:furnace", "minecraft:campfire",
    "minecraft:smoker", "minecraft:stonecutter", "minecraft:composter",
})
NETHER_FLOOR = 4
END_FLOOR = 8
_NETHER_HINTS = (
    "nether", "bastion", "piglin", "blaze", "ghast", "wither", "hoglin", "zoglin",
    "strider", "magma_cube", "soul_sand", "soul_soil", "crimson", "warped",
    "basalt", "glowstone", "debris", "fortress", "quartz_ore",
)
_END_HINTS = (
    "the_end", "betterend", "end_city", "end_stone", "endstone", "ender_dragon",
    "shulker", "chorus", "purpur", "end_island", "end_highland", "end_midland",
    "end_barren", "end_rod",
)


def _dim_of(text):
    """'nether' | 'end' | 'over' for one evidence string (loot id, biome id,
    spawn-egg source id)."""
    t = text.lower()
    if any(h in t for h in _END_HINTS):
        return "end"
    if any(h in t for h in _NETHER_HINTS):
        return "nether"
    return "over"


def dimension_floors(world_sources, obtainable_from_loot):
    """item -> (floor, dimension) for items whose only informative sources are
    nether/end flavoured. Evidence: biome lists (all biomes must agree), mob
    spawn-egg sources, loot table ids."""
    floors = {}
    items = set(world_sources) | set(obtainable_from_loot)
    for it in items:
        dims = set()
        for w in world_sources.get(it) or ():
            ev = list(w.get("biomes") or [])
            if w.get("source"):
                ev.append(w["source"])
            if ev:
                d = {_dim_of(e) for e in ev}
                dims.add("over" if "over" in d else ("end" if "end" in d else "nether"))
        for lid in obtainable_from_loot.get(it) or ():
            dims.add(_dim_of(lid))
        if not dims or "over" in dims:
            continue
        if "nether" in dims and "end" in dims:
            dims = {"nether"}  # reachable via the nether route: the lower band
        d = next(iter(dims))
        floors[it] = (END_FLOOR if d == "end" else NETHER_FLOOR, d)
    return floors


def build_progression(recipes, item_tags, seeds, categories, craft_tiers,
                      world_sources=None, obtainable_from_loot=None):
    """(progression_tier, progression_gate). See the block comment above."""
    world_sources = world_sources or {}
    floors = dimension_floors(world_sources, obtainable_from_loot or {})
    known = set(craft_tiers)
    routes = []  # (outs, slots, machine_cands, heat_cands, category)
    routed, had_ing = set(), set()
    for r in recipes:
        outs = [o for o in _outputs_of(r) if ":" in o and not o.startswith("tag:")]
        if not outs:
            continue
        slots = [_node_members(i, item_tags) for i in r["ingredients"]]
        had_ing.update(outs)
        if not any(k != "unresolved" for k, _ in slots):
            if not any(o in had_ing for o in outs):
                continue
            slots = [("unresolved", None)]
        extra = [m for m in r.get("extra_machines") or () if m in known]
        cat = categories.get(r.get("category")) or {}
        if cat and cat.get("machines_total", 0) <= MAX_CATEGORY_MACHINES:
            ms = list(cat.get("machines") or ())
        else:
            ms = [] if cat else list(r.get("machines") or ())
        extra_all = set(r.get("extra_machines") or ())
        if any(m in BASELINE_MACHINES for m in ms):
            cands = []  # a baseline machine runs it: no gate at all
        else:
            cands = [
                m for m in ms
                if m not in extra_all and m not in outs and m in known
            ]
        routes.append((outs, slots, cands, [m for m in extra if m not in outs],
                       r.get("category")))
        routed.update(outs)

    INF = MAX_TIER + 1
    depth = {}
    for it in set(seeds) | (set(craft_tiers) - routed):
        depth[it] = 0
    for it, (fl, _d) in floors.items():
        depth[it] = fl  # world-only nodes start at their dimension floor
    best = {}
    changed, rounds = True, 0
    while changed and rounds < 3 * MAX_TIER:
        changed = False
        rounds += 1
        for outs, slots, mcands, hcands, cat in routes:
            worst = -1
            ok = True
            for kind, v in slots:
                if kind == "unresolved":
                    continue
                if kind == "item":
                    d = depth.get(v)
                else:
                    d = None
                    for m in v:
                        dm = depth.get(m)
                        if dm is not None and (d is None or dm < d):
                            d = dm
                            if d == 0:
                                break
                if d is None:
                    ok = False
                    break
                if d > worst:
                    worst = d
            if not ok:
                continue
            ing = worst + 1
            mt, mid = 0, None
            if mcands:
                for m in mcands:
                    dm = depth.get(m)
                    if dm is not None and (mid is None or dm < mt):
                        mt, mid = dm, m
                if mid is None:
                    continue  # no machine obtainable yet
            ht, hid = 0, None
            for m in hcands:
                dm = depth.get(m)
                if dm is None:
                    ok = False
                    break
                if hid is None or dm > ht:
                    ht, hid = dm, m
            if not ok:
                continue
            cand = min(MAX_TIER, max(ing, mt, ht))
            for out in outs:
                if cand < depth.get(out, INF):
                    depth[out] = cand
                    changed = True
                    if mt > 0 or hid:
                        g = {"category": cat}
                        if mt > 0:
                            g["machine"], g["machine_tier"] = mid, mt
                        if hid:
                            g["heat"], g["heat_machine"], g["heat_tier"] = "heated", hid, ht
                        g["binding"] = (
                            "ingredients" if ing >= max(mt, ht)
                            else "heat" if ht >= mt else "machine"
                        )
                        best[out] = g
                    else:
                        best.pop(out, None)
    prog = {k: v for k, v in depth.items() if v <= MAX_TIER}
    gate = {k: v for k, v in best.items() if k in prog}
    for it, (fl, d) in floors.items():
        if it in prog and prog[it] == fl and it not in gate:
            gate[it] = {"dimension": d, "dimension_floor": fl, "binding": "dimension"}
    for it, ct in craft_tiers.items():
        if it not in prog:
            prog[it] = ct  # a machine/recipe cycle left it unresolved
            gate[it] = {"cycle": True}
        elif prog[it] < ct:
            prog[it] = ct  # loot/world source below the craft depth: keep depth
    return prog, gate


# ===========================================================================
# mod stats + graph assembly
# ===========================================================================

SIMPLE_TYPES = {
    "minecraft:crafting",
    "minecraft:smelting",
    "minecraft:blasting",
    "minecraft:smoking",
    "minecraft:campfire_cooking",
    "minecraft:stonecutting",
    "minecraft:smithing",
}


def _is_processing(rtype: str) -> bool:
    low = rtype.lower()
    if low in SIMPLE_TYPES:
        return False
    # Treat smelting/stonecutting/crafting as "simple"; everything else as processing-ish.
    return not (
        low.endswith(":crafting_shaped")
        or low.endswith(":crafting_shapeless")
        or low.endswith(":crafting_transmute")
        or low.endswith(":crafting_special")
        or low.endswith(":crafting_decorated_pot")
        or low == "crafting_shaped"
        or low == "crafting_shapeless"
        or low == "crafting_special"
        or low.endswith(":stonecutting")
        or low.endswith(":smelting")
        or low.endswith(":blasting")
        or low.endswith(":smoking")
        or low.endswith(":campfire_cooking")
        or low.endswith(":smithing_transform")
        or low.endswith(":smithing_trim")
    )


def build_mod_metadata(mods, mod_namespaces, items_out, recipes, tiers, edges, ownership):
    """mod_metadata{} keyed by mod id; also syncs stats back into mods[].

    ownership "jar": item namespaces = the mod id plus every asset/data
    namespace its jar declares (jar scan has no registry). "namespace": items
    belong to the registry namespace only, which fixes Create-addon inflation
    (a jar shipping assets for another mod's namespace is not that mod's)."""
    rec_count_by_ns = defaultdict(int)
    processing_rec_by_ns = defaultdict(int)
    rec_types_by_ns = defaultdict(Counter)
    for r in recipes:
        ns = r.get("mod") or "unknown"
        rec_count_by_ns[ns] += 1
        rtype = str(r.get("type") or "")
        rec_types_by_ns[ns][rtype] += 1
        if _is_processing(rtype):
            processing_rec_by_ns[ns] += 1

    max_tier_by_ns = defaultdict(lambda: -1)
    for item, tv in tiers.items():
        if not isinstance(item, str) or ":" not in item or item.startswith("fluid:"):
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
        if isinstance(out, str) and ":" in out and not out.startswith("fluid:"):
            craftable_count_by_ns[out.split(":", 1)[0]] += 1

    def _questline_stats(item_nss):
        recipe_count = sum(rec_count_by_ns.get(ns, 0) for ns in item_nss)
        processing_count = sum(processing_rec_by_ns.get(ns, 0) for ns in item_nss)
        craftable_count = sum(craftable_count_by_ns.get(ns, 0) for ns in item_nss)
        max_tier = max((max_tier_by_ns.get(ns, -1) for ns in item_nss), default=-1)
        types = Counter()
        for ns in item_nss:
            types.update(rec_types_by_ns.get(ns, {}))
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
        return {
            "recipe_count": recipe_count,
            "processing_recipe_count": processing_count,
            "craftable_item_count": craftable_count,
            "max_tier": max_tier,
            "recipe_types_top": [t for t, _c in types.most_common(3)],
            "questline_complexity": complexity,
            "questline_worthy": complexity in ("moderate", "complex"),
        }

    mod_metadata = {}
    for i, m in enumerate(mods):
        mid = (m.get("id") or "").strip()
        if not mid:
            continue
        entry = {k: v for k, v in m.items() if v not in ("", [], {}, None)}
        declared = mod_namespaces[i] if i < len(mod_namespaces) else set()
        item_nss = []
        candidates = [mid] if ownership == "namespace" else [mid, *sorted(declared)]
        for ns in candidates:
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
        if bool(jar) and (mid == jar or mid.lower().endswith(".jar")):
            entry["junk_jar"] = True
        stats_nss = item_nss if item_nss else (
            [mid] if mid in rec_count_by_ns or mid in craftable_count_by_ns or mid in max_tier_by_ns else []
        )
        entry.update(_questline_stats(stats_nss))
        for k in ("item_count", "item_namespaces", "content_mod", "junk_jar", "recipe_count",
                  "processing_recipe_count", "craftable_item_count", "max_tier",
                  "recipe_types_top", "questline_complexity", "questline_worthy"):
            if k in entry:
                m[k] = entry[k]
        prev = mod_metadata.get(mid)
        if prev is None or len(entry.get("description", "")) > len(prev.get("description", "")):
            if prev:
                for k, v in prev.items():
                    if k not in entry and v not in ("", [], {}, None):
                        entry[k] = v
            mod_metadata[mid] = entry
        else:
            for k, v in entry.items():
                if k not in prev and v not in ("", [], {}, None):
                    prev[k] = v
            if item_count and not prev.get("item_count"):
                prev["item_count"] = item_count
                prev["content_mod"] = True
                if len(item_nss) > 1 or (item_nss and item_nss[0] != mid):
                    prev["item_namespaces"] = item_nss
    return mod_metadata


def assemble_graph(model: Model, mods, mod_namespaces) -> dict:
    """Run edges/tiers/palettes/mod stats on the model and build the graph dict."""
    edges, tiers, craftable, unresolved_base = build_graph(
        model.recipes, model.item_tags, model.seeds
    )
    items_out = model.items
    prog, prog_gate = build_progression(
        model.recipes, model.item_tags, model.seeds, model.categories, tiers,
        model.world_sources, model.obtainable_from_loot,
    )
    sort_tiers = {**tiers, **prog}
    mod_metadata = build_mod_metadata(
        mods, mod_namespaces, items_out, model.recipes, tiers, edges, model.ownership
    )
    graph = {
        "source": model.source,
        "mods": mods,
        "mod_metadata": mod_metadata,
        "items": items_out,
        "display_names": model.display_names,
        "tags": model.tags_out,
        "edges": {o: sorted(e) for o, e in edges.items()},
        "tiers": dict(tiers),
        "craftable": sorted(craftable),
        "unresolved_ingredient_recipes": unresolved_base,
        "progression_tier": prog,
        "progression_gate": prog_gate,
        "palettes": build_palettes(items_out, sort_tiers, model.machines),
        "recipes": model.recipes,
        "loot": model.loot,
        "obtainable_from_loot": model.obtainable_from_loot,
        "coverage": model.coverage,
    }
    if model.source != "jei":
        graph["partial"] = True
    else:
        graph.update(
            {
                "fluids": model.fluids,
                "machines": model.machines,
                "world_sources": model.world_sources,
                "categories": model.categories,
                "info": model.info,
                "hidden_items": model.hidden_items,
            }
        )
    graph.update(model.extra)
    return graph
