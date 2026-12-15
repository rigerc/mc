#!/usr/bin/env python3
"""Validator + mechanical reward audit for Boundless: Quests questpacks.

Used by the qg-boundless skill (workflow step 7). Loads questpacks the way the
mod does (boundless_book.py), checks categories, sub-categories and quests
structurally, resolves every dependency, proves reachability (dependencies
must be claimed, category `dependency` locks a whole tab), and audits item
rewards mechanically: related namespace, tier vs. depth window, junk
blacklist, inventory existence, and the capability/material interleave share
per category.

With a quest graph from pack_graph.py, item / tag / entity / effect / biome /
dimension / advancement / loot-table IDs are checked against what the pack's
jars actually register, and a graph whose `boundless` section says the mod is
absent is an error.

Usage:
    python3 validate.py <game-dir | questpacks-dir | questpack-dir> [quest_graph.json]
                        [-o report.json]
    python3 validate.py <quest_graph.json> --check-ids <quest.json-or-dir> ...

A plan dir (a questpack root: `boundless/pack.json` + `data/<ns>/quests/`)
validates exactly like a live questpack. The optional plan-progress key
`status` only warns when it holds an unknown value.

Exit code 0 = no errors (warnings allowed), 1 = errors found, 2 = usage error
(no questpack found), 3 (--check-ids only) = no unknown IDs but some
`minecraft:` IDs could not be verified.
"""

import json
import re
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import boundless_book as bb  # noqa: E402
import graph_model as _gm  # noqa: E402  (colour families, shared with the palettes)

# A reward tier this far above the reachable tier window is worth checking.
TIER_WINDOW_SLACK = 4
# category "reward_profile" (plan metadata, ignored by the game): "materials" tabs pay
# materials, ammo or food by design, so a low capability share is expected
REWARD_PROFILES = ("mixed", "materials")

JUNK_PATTERNS = (
    "music_disc", "spawn_egg", "_statue", "_banner", "_trophy", "terrarium",
    "floating_", "miniature", "_logo", "_gui", "_in_hand", "_icon", "_placeholder",
    "command_block", "_xmas", "_christmas", "_halloween", "_easter", "_valentine",
    "_birthday", "_anniversary", "_spooky", "april_fools", "debug", "test_",
    "unknown_", "_variant",
)
# Two-token colours first so `light_blue` is matched as a unit.
COLOURS = (
    "light_blue", "light_gray", "white", "orange", "magenta", "yellow", "lime",
    "pink", "gray", "cyan", "purple", "blue", "brown", "green", "red", "black",
)
_JUNK_TOKEN_PATTERNS = tuple(tuple(t for t in p.strip("_").split("_") if t) for p in JUNK_PATTERNS)
_COLOUR_TOKEN_PATTERNS = tuple((c, tuple(c.split("_"))) for c in COLOURS)

CAPABILITY = (
    "machine", "engine", "controller", "mechanism", "reactor", "generator", "altar",
    "pedestal", "catalyst", "spellbook", "grimoire", "codex", "sword", "pickaxe", "axe",
    "bow", "crossbow", "hammer", "staff", "wand", "scythe", "spear", "trident", "shield",
    "helmet", "chestplate", "leggings", "boots", "backpack", "jetpack", "totem", "relic",
    "amulet", "ring", "charm", "talisman", "processor", "monitor", "grid", "drive",
    "crafter", "autocrafter", "manager", "upgrade", "drill", "press", "computer",
    "turtle", "modem", "speaker", "terminal", "control", "gun", "seat", "fan", "wheel",
    "propeller", "sail", "burner", "clutch", "battery", "gearbox", "display", "vault",
    "silo", "motor", "thruster", "wing", "submarine", "pressurizer", "floater", "winch",
    "connector", "wrench", "anvil", "station", "hatch", "pump", "sprinkler", "mattock",
    "excavator", "barrel", "chest",
)

ID_RE = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")
QUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.+-]+$")  # brigadier unquoted string

errors, warnings, notes = [], [], []


def err(where, msg):
    errors.append("%s: %s" % (where, msg))


def warn(where, msg):
    warnings.append("%s: %s" % (where, msg))


def note(where, msg):
    notes.append("%s: %s" % (where, msg))


def _tokens(short):
    return [t for t in re.split(r"[^a-z0-9]+", short.lower()) if t]


def _has_token_sequence(tokens, sequence):
    n = len(sequence)
    if not n or n > len(tokens):
        return False
    return any(tokens[i: i + n] == list(sequence) for i in range(len(tokens) - n + 1))


def is_junk(item_id, colour_keep=None):
    """Junk blacklist. A base-colour prefix marks a generic dye variant, except
    the DEFAULT variant of its family (create:white_sail, minecraft:white_dye):
    `colour_keep` is graph_model.colour_defaults(inventory); without a graph
    the white variant is the default."""
    short = str(item_id).split(":", 1)[-1]
    if "." in short:
        return True
    tokens = _tokens(short)
    if not tokens:
        return False
    if any(_has_token_sequence(tokens, p) for p in _JUNK_TOKEN_PATTERNS):
        return True
    for _name, colour_tokens in _COLOUR_TOKEN_PATTERNS:
        if tokens[: len(colour_tokens)] == list(colour_tokens):
            # Compound colour names are consumed before the single-token
            # colours below; only a base colour marks a generic variant.
            if len(colour_tokens) != 1:
                return False
            if colour_keep is not None:
                return item_id not in colour_keep
            return colour_tokens[0] != "white"
    return False


def is_capability(item_id):
    short = item_id.split(":", 1)[-1].lower()
    return any(re.search(r"(?:^|_)%s(?:_|$)" % re.escape(m), short) for m in CAPABILITY)


def vanilla_coverage(items):
    if not items:
        return "partial"
    sentinels = ("minecraft:torch", "minecraft:oak_log", "minecraft:iron_pickaxe",
                 "minecraft:campfire", "minecraft:apple")
    return "full" if all(s in items for s in sentinels) else "partial"


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ------------------------------------------------------------------ graph view

class Inventory:
    """What the pack registers, from quest_graph.json (empty when no graph)."""

    def __init__(self, graph):
        self.graph = graph if isinstance(graph, dict) else None
        g = self.graph or {}
        self.items = set()
        for _ns, lst in (g.get("items") or {}).items():
            self.items.update(lst if isinstance(lst, list) else [])
        self.item_tags = {t.split(":", 1)[1] for t in (g.get("tags") or {}) if t.startswith("item:")}
        self.block_tags = {t.split(":", 1)[1] for t in (g.get("tags") or {}) if t.startswith("block:")}
        b = g.get("boundless") or {}
        self.boundless = b
        reg = b.get("registries") or {}
        self.reg = {k: set(v) for k, v in reg.items() if isinstance(v, list)}
        self.vanilla_items = vanilla_coverage(self.items) == "full"
        self.vanilla_regs = bool(b.get("vanilla_registries"))
        self.names = g.get("display_names") or {}
        # items of mods the JEI export predates, read from their jars: real IDs, no recipes
        self.jar_only = set(g.get("jar_only_items") or [])
        self.colour_keep = _gm.colour_defaults(self.items) if self.graph else None

    def known(self, kind, rid):
        """True / False / None (cannot tell: no graph or vanilla not scanned)."""
        if not self.graph:
            return None
        vanilla = rid.startswith("minecraft:")
        if kind == "item":
            if rid in self.jar_only:
                return None
            if rid in self.items:
                return True
            return None if vanilla and not self.vanilla_items else False
        if kind == "item_tag":
            if rid in self.item_tags or rid in self.block_tags:
                return True
            return None if rid.startswith(("minecraft:", "c:")) else False
        bucket = self.reg.get(kind)
        if bucket is None:
            return None
        if rid in bucket:
            return True
        return None if vanilla and not self.vanilla_regs else False


# ------------------------------------------------------------------ reachability

def compute_reachability(book):
    quests = book.quests
    reachable = set()
    changed = True
    while changed:
        changed = False
        for qid, rec in quests.items():
            if qid in reachable:
                continue
            deps = bb.required_deps(rec)
            if not all(d in reachable for d in deps):
                continue
            cat = book.categories.get(rec["category"])
            gate = bb.opt_str(cat["data"], "dependency") if cat else None
            if gate and gate.strip() and gate in quests and gate not in reachable:
                continue
            reachable.add(qid)
            changed = True
    return reachable


def _refs(book, qid):
    rec = book.quests[qid]
    out = [d for d in bb.required_deps(rec) if d in book.quests]
    cat = book.categories.get(rec["category"])
    gate = bb.opt_str(cat["data"], "dependency") if cat else None
    if gate and gate in book.quests:
        out.append(gate)
    return out


def _find_cycle(start, refs, allowed, finished):
    """One cycle path from `start` (iterative DFS), or None."""
    path, position = [start], {start: 0}
    stack = [(start, iter(refs.get(start, [])))]
    while stack:
        node, children = stack[-1]
        advanced = False
        for target in children:
            if target not in allowed:
                continue
            if target in position:
                return path[position[target]:] + [target]
            if target in finished:
                continue
            position[target] = len(path)
            path.append(target)
            stack.append((target, iter(refs.get(target, []))))
            advanced = True
            break
        if not advanced:
            stack.pop()
            position.pop(node, None)
            path.pop()
            finished.add(node)
    return None


def find_cycles(book, dead):
    refs = {q: [r for r in _refs(book, q) if r in dead] for q in dead}
    finished, cycles, seen = set(), [], set()
    for start in sorted(dead):
        if start in finished:
            continue
        cycle = _find_cycle(start, refs, dead, finished)
        if cycle and frozenset(cycle) not in seen:
            seen.add(frozenset(cycle))
            cycles.append(cycle)
    return cycles


def compute_depths(book):
    depth = {q: 0 for q in book.quests}
    for _ in range(len(depth) + 1):
        changed = False
        for q in book.quests:
            parents = [d for d in bb.required_deps(book.quests[q]) if d in depth]
            if parents:
                c = 1 + max(depth[p] for p in parents)
                if c > depth[q]:
                    depth[q] = c
                    changed = True
        if not changed:
            break
    return depth


def compute_tier_windows(book, tiers):
    """Highest progression tier the player has reached when a quest unlocks: the
    max tier of its own objectives and of every quest it requires (a cheap
    objective behind a long chain is still a late quest). None when nothing on
    the way has a known tier."""
    own = {}
    for qid, rec in book.quests.items():
        vals = [tiers[i] for i in bb.target_items(rec) if _num(tiers.get(i))]
        own[qid] = max(vals) if vals else None
    windows = dict(own)
    for _ in range(len(windows) + 1):
        changed = False
        for qid, rec in book.quests.items():
            vals = [windows[d] for d in bb.required_deps(rec) if _num(windows.get(d))]
            if _num(windows.get(qid)):
                vals.append(windows[qid])
            best = max(vals) if vals else None
            if best != windows.get(qid):
                windows[qid] = best
                changed = True
        if not changed:
            break
    return windows


# ------------------------------------------------------------------ checks

def check_unknown_keys(where, data, allowed, what):
    for k in data:
        if k not in allowed:
            warn(where, "unknown %s key %r - the mod ignores it (typo?)" % (what, k))


def check_status(where, data):
    s = data.get("status")
    if s is not None and (not isinstance(s, str) or s.strip().lower() not in bb.STATUS_VALUES):
        warn(where, "unknown status %r (expected one of %s)" % (s, ", ".join(bb.STATUS_VALUES)))


def check_text(where, field, text):
    """Boundless style tokens: '/' + w r g b y o a p x l i e h restyles text."""
    if not isinstance(text, str):
        return
    styled = False  # a colour/format code earlier in the text is still open
    tokens = list(bb.iter_format_tokens(text))
    resets = [pos for pos, tok in tokens if tok[1].lower() == "x"]
    for pos, tok in tokens:
        before = text[pos - 1] if pos > 0 else " "
        word = re.match(r"/[A-Za-z]+", text[pos:]).group(0)[1:]
        is_reset = tok[1].lower() == "x"
        if is_reset and styled:
            # '/oCreate/x' closes an open style: the documented, intended form
            styled = False
            continue
        styled = not is_reset
        if before.isalnum():
            snippet = text[max(0, pos - 8): pos + 6]
            warn(where, "%s: %r inside %r is a style code (%s) - write 'x or y' / 'x - y' "
                 "or put a space after the slash" % (field, tok, snippet.strip(), describe_token(tok)))
        elif len(word) >= 3 and word.islower() and not before.isalnum() and not is_reset \
                and not any(r > pos for r in resets):
            # a later '/x' closes it ('/wunbored/x'): a deliberate style, not a mistyped command
            note(where, "%s: '/%s' starts with style code %r (%s) - fine if intended; a "
                 "command like /boundless must be written without the slash"
                 % (field, word, tok, describe_token(tok)))


def check_vanilla_codes(where, field, text):
    """Descriptions also take &/\u00a7 codes: 'R&D' turns the rest light purple."""
    if not isinstance(text, str):
        return
    for pos, tok in bb.iter_vanilla_tokens(text):
        before = text[pos - 1] if pos > 0 else " "
        if tok[0] == "&" and before.isalnum():
            snippet = text[max(0, pos - 6): pos + 6]
            warn(where, "%s: %r inside %r is a vanilla format code - write 'and' or '& ' with spaces"
                 % (field, tok, snippet.strip()))


def describe_token(tok):
    return {
        "w": "aqua", "r": "red", "g": "green", "b": "blue", "y": "yellow", "o": "gold",
        "a": "gray", "p": "purple", "x": "reset", "l": "bold", "i": "italic",
        "e": "obfuscated", "h": "pulsing highlight",
    }.get(tok[1].lower(), "style")


def check_icon(where, icon, inv, field="icon"):
    if icon is None:
        return
    if not isinstance(icon, str) or not icon.strip():
        warn(where, "%s must be an item ID string" % field)
        return
    if "textures/" in icon:
        return  # texture path icon
    base, tag = bb.item_base(icon)
    if tag:
        warn(where, "%s %r is a tag - icons need an item ID" % (field, icon))
        return
    if not ID_RE.match(base):
        warn(where, "%s %r is not a valid item ID" % (field, icon))
        return
    if inv.known("item", base) is False:
        warn(where, "%s %r is not in the scanned inventory - it renders as a quest book" % (field, base))


def check_categories(book, inv):
    by_order = {}
    for cid, rec in book.categories.items():
        d, where = rec["data"], "category %s" % cid
        if cid == "all":
            err(where, "\"all\" is the built-in All tab - pick another id")
        if not isinstance(d.get("name"), str) or not d["name"].strip():
            warn(where, "no name - the tab shows the raw id")
        if "icon" not in d:
            warn(where, "no icon - defaults to minecraft:book")
        check_icon(where, d.get("icon"), inv)
        if "order" in d and bb.as_int(d["order"], None) is None:
            err(where, "order must be an integer")
        by_order.setdefault(bb.as_int(d.get("order"), 0), []).append(cid)
        layout = bb.opt_str(d, "layout")
        if layout is not None and layout.lower() not in ("tree", "list"):
            warn(where, "layout %r is not 'tree' - shown as a list" % layout)
        for key in ("auto_complete", "exclude_from_all", "background_darkening"):
            if key in d and not bb.is_bool_like(d[key]):
                warn(where, "%s %r is not true/false - read as false" % (key, d[key]))
        dep = bb.opt_str(d, "dependency")
        if dep and dep.strip():
            gate = book.quests.get(dep)
            if gate is None:
                warn(where, "dependency %r is not a quest - the tab is never locked" % dep)
            elif gate["category"] == cid:
                err(where, "dependency %r is inside this locked category - it can never be claimed" % dep)
        check_unknown_keys(where, d, bb.CATEGORY_KEYS, "category")
        check_status(where, d)
    for order, ids in sorted(by_order.items()):
        if len(ids) > 1:
            note("(book)", "categories %s share order %d - tabs fall back to name order" % (", ".join(sorted(ids)), order))
    if not book.categories and book.quests:
        err("(book)", "no category files (quests/categories/*.json) - quests show only under All")


def check_subcategories(book, inv):
    used = {(r["category"], r["subcategory"]) for r in book.quests.values() if r["subcategory"]}
    by_cat = {}
    for key, rec in book.subcategories.items():
        d, where = rec["data"], "sub-category %s" % key
        cat = rec["category"]
        if cat and cat not in book.categories:
            warn(where, "category %r has no category file" % cat)
        if not cat:
            note(where, "no category - matches this id in every category")
        if not isinstance(d.get("name"), str) or not d["name"].strip():
            note(where, "no name - shown as the prettified id")
        check_icon(where, d.get("icon"), inv)
        if "order" in d and bb.as_int(d["order"], None) is None:
            err(where, "order must be an integer")
        for k in ("default_open", "defaultOpen"):
            if k in d and not bb.is_bool_like(d[k]):
                warn(where, "%s %r is not true/false - read as false" % (k, d[k]))
        if not any(s == rec["id"] and (not cat or c == cat) for c, s in used):
            note(where, "no quest uses this sub-category - it is not shown")
        by_cat.setdefault(cat, []).append(rec)
        check_unknown_keys(where, d, bb.SUBCATEGORY_KEYS, "sub-category")
        check_status(where, d)
    for cat, recs in by_cat.items():
        by_file = [r["id"] for r in sorted(recs, key=lambda r: r["sort_key"])]
        by_order = [r["id"] for r in sorted(recs, key=lambda r: (bb.as_int(r["data"].get("order"), 0), r["sort_key"]))]
        if by_file != by_order:
            warn("category %s" % (cat or "*"),
                 "sub-categories are listed in file-name order (%s) but their \"order\" "
                 "fields say %s - prefix the file names (01-..., 02-...) to match"
                 % (", ".join(by_file), ", ".join(by_order)))
        prefixes = {}
        for r in recs:
            m = re.match(r"(\d+)[-_]", r["file"].name)
            if m:
                prefixes[r["file"].name] = m.group(1)
        if len({len(v) for v in prefixes.values()}) > 1:
            by_num = sorted(prefixes, key=lambda n: (int(prefixes[n]), n))
            if by_num != sorted(prefixes, key=str.lower):
                warn("category %s" % (cat or "*"),
                     "sub-category file prefixes have different widths (%s) and the list sorts by file "
                     "name, so 10- comes before 2- - zero-pad them (01-, 02-, ... 10-)"
                     % ", ".join(sorted(prefixes, key=str.lower)))


def check_target(where, t, inv, rec):
    kind, ids, label = t["kind"], t["ids"], t.get("label", "completion")
    w = "%s %s" % (where, label)
    if kind in ("item", "submit"):
        for i in ids:
            base, tag = bb.item_base(i)
            if not ID_RE.match(base):
                err(w, "%r is not a valid item ID or #tag" % i)
                continue
            k = inv.known("item_tag" if tag else "item", base)
            if k is False:
                (err if not tag else warn)(w, "%s %r is not in the scanned inventory - the objective can never complete"
                                           % ("tag" if tag else "item", ("#" if tag else "") + base))
            elif k is None and base in inv.jar_only:
                warn(w, "item %r is from a mod the JEI export predates (jar_only) - the ID exists, "
                     "its recipe and tier are unverified; re-export to check" % base)
            elif not tag and is_junk(base, inv.colour_keep):
                note(w, "objective item %r matches the junk blacklist" % base)
        if t.get("consumed") and kind == "item":
            note(w, "quest type %r: these items are taken on claim" % rec["type"])
        return
    if kind == "entity":
        for i in ids:
            if i.startswith("#"):
                err(w, "kill %r: entity tags are not supported (kills are counted per exact entity ID)" % i)
            elif not ID_RE.match(i):
                err(w, "kill %r is not a valid entity ID" % i)
            elif inv.known("entities", i) is False:
                warn(w, "entity %r is not registered by any scanned mod" % i)
        return
    reg = {"effect": "effects", "biome": "biomes", "dimension": "dimensions",
           "advancement": "advancements"}.get(kind)
    if reg:
        rid = ids[0] if ids else ""
        if not rid.strip():
            err(w, "%s target has no ID" % kind)
        elif rid.startswith("#"):
            err(w, "%s %r: tags are not supported, use one exact ID per objective" % (kind, rid))
        elif not ID_RE.match(rid if ":" in rid else "minecraft:" + rid):
            err(w, "%s %r is not a valid ID" % (kind, rid))
        elif inv.known(reg, rid if ":" in rid else "minecraft:" + rid) is False:
            warn(w, "%s %r is not found in the scanned jars" % (kind, rid))
        return
    if kind == "observe":
        rid = ids[0] if ids else ""
        full = rid if ":" in rid else "minecraft:" + rid
        if not ID_RE.match(full):
            err(w, "observe %r is not a valid entity/block/item ID" % rid)
        elif inv.graph and inv.known("entities", full) is False and inv.known("item", full) is False:
            warn(w, "observe %r is neither a scanned entity nor block/item" % rid)
        return
    if kind == "xp":
        mode = (ids[0] if ids else "").strip().lower()
        if mode not in ("points", "levels"):
            warn(w, "xp mode %r is not points/levels - treated as points" % (ids[0] if ids else ""))
        note(w, "xp objectives are spent on claim (%d %s)" % (t["count"], mode or "points"))
        return
    if kind == "levelup_level":
        if inv.graph and not inv.boundless.get("levelup_loaded"):
            err(w, "levelup_level needs the LevelUp mod, which is not in the pack - never completes")
        return
    if kind == "field":
        if not (ids and ids[0].strip()):
            err(w, "field objective has no expected answer")
        if not t.get("hint"):
            note(w, "field objective without field_text - the player gets no hint")
        return


def check_quests(book, inv, game_dir):
    media_root = Path(game_dir) / "config" / "boundless" / "media" if game_dir else None
    sub_ids = set(book.subcategories)
    origins = {}
    for qid, rec in sorted(book.quests.items()):
        d, where = rec["data"], "quest %s" % qid
        if "id" in d and not isinstance(d["id"], str):
            warn(where, "\"id\" should be a string")
        if not QUEST_ID_RE.match(qid):
            warn(where, "id %r needs quotes in /boundless commands - use [a-z0-9_]" % qid)
        if qid == "all":
            err(where, "\"all\" collides with /boundless complete|reset all")
        if not rec["name"].strip():
            warn(where, "no name - the list shows the raw id")
        if not rec["category_given"]:
            err(where, "no category - the quest falls into 'misc' and shows only under All")
        elif rec["category"] not in book.categories:
            err(where, "category %r has no category file" % rec["category"])
        sub = rec["subcategory"]
        if sub and "%s::%s" % (rec["category"], sub) not in sub_ids and "::%s" % sub not in sub_ids:
            warn(where, "sub-category %r has no file in category %r - auto-created with a "
                 "prettified name and the category icon" % (sub, rec["category"]))
        desc = d.get("description")
        if not isinstance(desc, str) or not desc.strip():
            warn(where, "no description - every quest should explain the why")
        check_text(where, "description", desc)
        check_vanilla_codes(where, "description", desc)
        check_text(where, "name", d.get("name"))
        tr = d.get("translations")
        if tr is not None:
            if not isinstance(tr, dict):
                warn(where, "translations must be an object {locale: {name, description}}")
            else:
                for loc, obj in tr.items():
                    if not isinstance(obj, dict):
                        warn(where, "translations.%s must be an object" % loc)
                        continue
                    check_text(where, "translations.%s.description" % loc, obj.get("description"))
                    check_vanilla_codes(where, "translations.%s.description" % loc, obj.get("description"))
        check_icon(where, d.get("icon"), inv)
        media = d.get("media")
        if isinstance(media, str) and media.strip() and media_root is not None:
            if not (media_root / media.replace("\\", "/")).is_file():
                warn(where, "media %r not found in %s" % (media, media_root))
        for key in ("optional", "repeatable", "auto_complete", "autoComplete", "hiddenUnderDependency",
                    "hidden_under_dependency", "lock_after_dependency", "lockAfterDependency", "tree_origin"):
            if key in d and not bb.is_bool_like(d[key]):
                warn(where, "%s %r is not true/false - read as false" % (key, d[key]))
        if "hidden_under_dependency" in d and "hiddenUnderDependency" in d:
            warn(where, "both hiddenUnderDependency and hidden_under_dependency - the camelCase key wins")
        if "dependencies" in d and not isinstance(d["dependencies"], (list, str)):
            err(where, "dependencies must be a quest id string or a list of ids")
        for dep in rec["deps"]:
            if dep == qid:
                err(where, "depends on itself - can never unlock")
            elif dep not in book.quests:
                if dep in (inv.boundless.get("builtin_quests") or []):
                    warn(where, "dependency %r is a quest of the built-in vanilla questpack - "
                         "breaks if UI.enableBuiltinQuestPack is turned off" % dep)
                else:
                    err(where, "dependency %r is not a quest - this quest can never unlock" % dep)
            elif (not rec["optional"] and book.quests[dep]["optional"] and dep not in rec["incompatible"]):
                warn(where, "required quest depends on optional quest %r - rejecting %r locks this one forever"
                     % (dep, dep))
        for dep in rec["incompatible"]:
            if dep not in book.quests:
                warn(where, "incompatible dependency %r is not a quest" % dep)
        if rec["lock_after"] and not rec["deps"]:
            warn(where, "lock_after_dependency without dependencies does nothing")
        # completion
        for label, msg in rec["completion_problems"]:
            (err if "fails to load" in msg else warn)(where, "%s %s" % (label, msg))
        if rec["completion_format"] == "legacy":
            note(where, "legacy completion format - the editor rewrites it as {\"complete\": [...]}")
        if not rec["targets"]:
            warn(where, "no objectives - completes as soon as its dependencies are claimed "
                 "(add a {\"check\": \"...\"} target for read-only quests)")
        for t in rec["targets"]:
            check_target(where, t, inv, rec)
        if rec["type"] not in ("collection", "submission", "submit"):
            if "type" in d:
                note(where, "type %r has no effect (only submission/submit change behaviour)" % rec["type"])
        # rewards
        rw = rec["rewards"]
        for label, msg in rec["reward_problems"]:
            warn(where, "%s %s" % (label, msg))
        rd = d.get("reward")
        if isinstance(rd, dict):
            check_unknown_keys(where, rd, bb.REWARD_KEYS, "reward")
            if "count" in rd and "exp" not in rd and "item" not in rd:
                warn(where, "reward.count is the XP amount but reward.exp is missing - no XP is given")
            if "exp" in rd and not bb.has_exp(rw):
                warn(where, "reward.exp without a positive reward.count - no XP is given")
            if "item" in rd and "exp" in rd:
                warn(where, "single-item reward plus exp share reward.count - use reward.items")
        if bb.reward_count(rw) == 0:
            warn(where, "no rewards")
        if rw["exp_type"]:
            et = rw["exp_type"].lower()
            if et not in bb.EXP_TYPES:
                warn(where, "reward.exp %r is not points/levels/levelup/levelup_levels - given as points" % rw["exp_type"])
            elif et.startswith("levelup") and inv.graph and not inv.boundless.get("levelup_loaded"):
                err(where, "reward.exp %r needs the LevelUp mod, which is not in the pack" % rw["exp_type"])
        for r in rw["items"]:
            if r["count"] > 64 * 36:
                warn(where, "%s count %d is more than an inventory holds" % (r["label"], r["count"]))
            if len(r["ids"]) > 1:
                note(where, "%s: each of the %d units is rolled at random from %d items"
                     % (r["label"], r["count"], len(r["ids"])))
            for i in r["ids"]:
                base, tag = bb.item_base(i)
                if tag:
                    err(where, "%s %r: rewards need an item ID, not a tag - skipped at claim" % (r["label"], i))
                elif not ID_RE.match(base):
                    err(where, "%s %r is not a valid item ID - skipped at claim" % (r["label"], i))
        for c in rw["commands"] + rw["functions"]:
            m = re.match(r"^/?loot give @s loot (\S+)\s*$", c.get("command") or "")
            if m:
                if inv.known("loot_tables", m.group(1)) is False:
                    warn(where, "%s loot table %r not found in the scanned jars" % (c["label"], m.group(1)))
                continue
            note(where, "%s runs at permission level 4: %s" % (c["label"], c.get("command") or c.get("function")))
            if not c.get("title"):
                note(where, "%s has no title - the book shows the raw command" % c["label"])
        for lt in rw["loot_tables"]:
            if inv.known("loot_tables", lt["lootTable"]) is False:
                warn(where, "%s loot table %r not found in the scanned jars" % (lt["label"], lt["lootTable"]))
        for a in rw["advancements"]:
            if inv.known("advancements", a["advancement"]) is False:
                warn(where, "%s advancement %r not found in the scanned jars" % (a["label"], a["advancement"]))
        tb = d.get("tree_background")
        if tb is not None and str(tb).lower() not in bb.TREE_BACKGROUNDS:
            warn(where, "tree_background %r is not one of %s" % (tb, ", ".join(bb.TREE_BACKGROUNDS)))
        if bb.as_bool(d.get("tree_origin"), False):
            origins.setdefault(rec["category"], []).append(qid)
        cat = book.categories.get(rec["category"])
        if cat and str(bb.opt_str(cat["data"], "layout") or "").lower() == "tree":
            if rec["tree_x"] == -1 or rec["tree_y"] == -1:
                note(where, "tree category but no tree_x/tree_y - placed on an automatic 4-wide grid")
        check_unknown_keys(where, d, bb.QUEST_KEYS, "quest")
        check_status(where, d)
    for cat, ids in origins.items():
        if len(ids) > 1:
            warn("category %s" % cat, "several tree_origin quests (%s) - the view centres on the first" % ", ".join(ids))


def check_book(book, inv, game_dir):
    for f, msg in book.broken:
        err("(file) %s" % f, msg)
    for kind, key, kept, dropped in book.duplicates:
        err("(book)", "duplicate %s id %r in %s and %s - only one loads" % (kind, key, kept, dropped))
    builtin = set(inv.boundless.get("builtin_quests") or [])
    for qid in sorted(set(book.quests) & builtin):
        warn("quest %s" % qid, "same id as a quest in the built-in vanilla questpack - one replaces the other "
             "(set UI.enableBuiltinQuestPack = false in config/boundless-common.toml or rename)")
    check_categories(book, inv)
    check_subcategories(book, inv)
    check_quests(book, inv, game_dir)

    # entry quests per category
    by_cat = {}
    for rec in book.quests.values():
        by_cat.setdefault(rec["category"], []).append(rec)
    for cid, recs in sorted(by_cat.items()):
        if not any(not bb.required_deps(r) for r in recs):
            warn("category %s" % cid, "no entry quest (every quest has dependencies) - the tab "
                 "starts empty or locked until another category progresses")
        # reading order: dependency listed below its dependent in the same group
        for r in recs:
            for dep in bb.required_deps(r):
                o = book.quests.get(dep)
                if o and o["category"] == r["category"] and o["subcategory"] == r["subcategory"] \
                        and o["sort_key"] > r["sort_key"]:
                    note("quest %s" % r["id"], "listed above its dependency %r - rename the files so the "
                         "list reads in progression order" % dep)

    reachable = compute_reachability(book)
    dead = set(book.quests) - reachable
    if dead:
        cycles = find_cycles(book, dead)
        in_cycle = {q for c in cycles for q in c[:-1]}
        for c in cycles:
            err("(book)", "dependency cycle: %s (these quests can never unlock)" % " -> ".join(c))
        rest = dead - in_cycle
        if rest:
            err("(book)", "unreachable quests (wait on a quest or locked category that never unlocks): %s"
                % ", ".join(sorted(rest)))


def reward_audit(book, inv):
    graph = inv.graph
    # progression_tier (craft depth raised by machine/heat/dimension gates) when
    # the graph has it (JEI source); plain craft depth (`tiers`) otherwise.
    tiers = graph.get("tiers") if isinstance(graph.get("tiers"), dict) else {}
    if isinstance(graph.get("progression_tier"), dict) and graph["progression_tier"]:
        tiers = graph["progression_tier"]
    palettes = graph.get("palettes") if isinstance(graph.get("palettes"), dict) else {}
    meta = graph.get("mod_metadata") if isinstance(graph.get("mod_metadata"), dict) else {}
    craftable = set(graph.get("craftable") or [])
    loot = graph.get("obtainable_from_loot") if isinstance(graph.get("obtainable_from_loot"), dict) else {}
    outputs, outputs_with_items = set(), set()
    for r in graph.get("recipes") or []:
        if isinstance(r, dict) and isinstance(r.get("result_item"), str):
            outputs.add(r["result_item"])
            if any(isinstance(i, dict) and i.get("kind") == "item" for i in r.get("ingredients") or []):
                outputs_with_items.add(r["result_item"])
    opaque = outputs - outputs_with_items
    windows = compute_tier_windows(book, tiers)
    depths = compute_depths(book)
    vanilla_warned = False
    for rec in book.quest_list():
        qid, where = rec["id"], "quest %s" % rec["id"]
        obj_items = [i for i in bb.target_items(rec) if not i.startswith("#")]
        obj_ns = {i.split(":", 1)[0] for i in obj_items}
        related = set(obj_ns)
        if obj_ns:
            related.add("minecraft")
            for ns in obj_ns:
                m = meta.get(ns)
                if isinstance(m, dict):
                    related.update(x for x in (m.get("item_namespaces") or []) + (m.get("depends") or [])
                                   if isinstance(x, str))
        window, depth = windows.get(qid), depths.get(qid, 0)
        for raw, label in bb.reward_items(rec):
            it, tag = bb.item_base(raw)
            if tag or not ID_RE.match(it):
                continue
            ns = it.split(":", 1)[0]
            k = inv.known("item", it)
            if k is None and ns == "minecraft" and not vanilla_warned:
                vanilla_warned = True
                warn("(graph)", "vanilla coverage incomplete (graph built without --vanilla-dir) - "
                     "minecraft: reward IDs are not verified")
            elif k is False:
                warn(where, "reward %s item %r not found in scanned inventory - skipped at claim" % (label, it))
            elif k is None and it in inv.jar_only:
                warn(where, "reward %s item %r is from a mod the JEI export predates (jar_only) - "
                     "tier unverified" % (label, it))
            if is_junk(it, inv.colour_keep):
                warn(where, "reward %s item %r matches the junk blacklist" % (label, it))
            if related and ns not in related:
                warn(where, "reward %s item %r namespace %s is not related to the objective namespaces %s"
                     % (label, it, ns, sorted(obj_ns)))
            if tiers:
                t = tiers.get(it)
                if t is None:
                    if not (loot.get(it) or it in craftable or it in outputs
                            or (ns == "minecraft" and not inv.vanilla_items)):
                        warn(where, "reward %s item %r has no recipe tier and no loot source - how does "
                             "the player obtain it?" % (label, it))
                elif _num(t) and _num(window) and t >= window + TIER_WINDOW_SLACK and not (
                        obj_items and all(i in opaque for i in obj_items)):
                    warn(where, "reward %s item %r tier %s is above the reachable tier window %s "
                         "(highest objective tier on the way here; depth %d, slack %d)"
                         % (label, it, t, window, depth, TIER_WINDOW_SLACK))
    if not palettes:
        return
    by_cat = {}
    for rec in book.quests.values():
        by_cat.setdefault(rec["category"], []).append(rec)
    for cid, recs in by_cat.items():
        caps = total = non_vanilla = 0
        for rec in recs:
            for raw, _label in bb.reward_items(rec):
                it, tag = bb.item_base(raw)
                if tag:
                    continue
                total += 1
                caps += 1 if is_capability(it) else 0
                non_vanilla += 0 if it.startswith("minecraft:") else 1
        where = "category %s" % cid
        profile = str(((book.categories.get(cid) or {}).get("data") or {}).get("reward_profile") or "mixed").lower()
        if profile not in REWARD_PROFILES:
            warn(where, "reward_profile %r is not one of %s" % (profile, ", ".join(REWARD_PROFILES)))
        if total >= 10 and non_vanilla:
            share = caps / total
            if profile == "materials" and abs(share - 0.41) > 0.25:
                note(where, "capability reward share %.0f%% over %d item rewards (reward_profile "
                     "materials: pays materials, ammo or food by design)" % (share * 100, total))
            elif caps in (0, total):
                note(where, "capability reward share %.0f%% over %d item rewards; single-category "
                     "chapters may have a valid theme-specific mix" % (share * 100, total))
            elif abs(share - 0.41) > 0.25:
                warn(where, "capability reward share %.0f%% over %d item rewards (target ~40%%, warned "
                     "outside 16-66%%)" % (share * 100, total))
        elif total >= 4 and non_vanilla:
            note(where, "only %d item rewards - too few for a reliable interleave audit" % total)


def _pack_section(graph):
    """(section, backend) of the graph's `packwiz` or `riven` staging block."""
    if not isinstance(graph, dict):
        return None, ""
    for backend in ("packwiz", "riven"):
        if isinstance(graph.get(backend), dict) and graph[backend]:
            return graph[backend], backend
    return None, ""


def _mod_info(m):
    """The side/optional annotation of a graph mod, whichever backend wrote it."""
    for key in ("packwiz", "riven"):
        if isinstance(m.get(key), dict):
            return m[key]
    return None


def _graph_stale(backend, section, target):
    """True when the pack's mod set changed since the graph was built."""
    if not section.get("signature"):
        return False
    if backend == "riven":
        import riven_resolve as rvn
        root = rvn.find_pack_root(target, search_up=6)
        return bool(root) and rvn.mods_signature(root) != section["signature"]
    import packwiz_resolve as pwz
    root = pwz.find_pack_root(target)
    return bool(root) and pwz.mods_signature(root) != section["signature"]


def check_pack(book, graph, target):
    """Pack-aware checks (packwiz or Riven): partial graph, stale graph, mod side/optional
    for the items quests use, and the Boundless install."""
    pw, backend = _pack_section(graph)
    if not pw:
        return
    unresolved = pw.get("unresolved") or []
    if unresolved:
        warn("(pack)", "graph is partial: %d mod(s) could not be downloaded (%s) - ID checks for "
             "their namespaces may false-positive"
             % (len(unresolved), ", ".join(str(u.get("filename") or u.get("id")) for u in unresolved)))
    try:
        if _graph_stale(backend, pw, target):
            warn("(pack)", "the pack's mods changed since the graph was built (staged %s) - rerun pack_graph.py"
                 % pw.get("staged_at", "?"))
    except Exception as e:
        warn("(pack)", "staleness check skipped: %s" % e)
    ns_info = {}
    for m in graph.get("mods") or []:
        if isinstance(m, dict) and _mod_info(m) and m.get("id"):
            # a jar that bundles vanilla-namespaced metadata (e.g. Controlify) must not
            # claim the game's own namespaces
            if str(m["id"]).lower() in ("minecraft", "neoforge", "c"):
                continue
            ns_info[str(m["id"]).lower()] = (m.get("name") or m["id"], _mod_info(m))
    for rec in book.quest_list():
        ids = [bb.item_base(i)[0] for i in bb.target_items(rec)] + [bb.item_base(i)[0] for i, _ in bb.reward_items(rec)]
        for ns in sorted({i.split(":", 1)[0] for i in ids if ":" in i}):
            hit = ns_info.get(ns)
            if not hit:
                continue
            name, info = hit
            where = "quest %s" % rec["id"]
            if info.get("optional"):
                warn(where, "uses items from optional mod %s (%s) - players who disable it cannot "
                     "complete or claim this" % (name, ns))
            if info.get("side") == "client":
                warn(where, "uses items from client-only mod %s (%s)" % (name, ns))
            elif info.get("side") == "server":
                warn(where, "uses items from server-only mod %s (%s)" % (name, ns))
    b = graph.get("boundless") or {}
    try:
        import boundless_install as binst
        root = None
        if backend == "riven":
            import riven_resolve as rvn
            root = rvn.find_pack_root(target, search_up=6)
        else:
            import packwiz_resolve as pwz
            root = pwz.find_pack_root(target)
        info = binst.scan(root)
        if info["boundless"] and info["loader"] in ("fabric", "forge"):
            err("(pack)", "Boundless is the %s build (%s) - add the NeoForge one: %s"
                % (info["loader"], info["boundless"].get("filename"), binst.add_command("<neoforge version id>", backend)))
        for label, meta in info["others"]:
            warn("(pack)", "%s is installed alongside Boundless (%s) - two quest books in one pack"
                 % (label, meta))
    except Exception as e:
        warn("(pack)", "install check skipped: %s" % e)
    jar = b.get("jar") or ""
    if jar and binst_loader(jar) in ("fabric", "forge"):
        err("(pack)", "the scanned Boundless jar %s is not a NeoForge build" % jar)
    for m in graph.get("mods") or []:
        if isinstance(m, dict) and m.get("id") == "boundless":
            info = _mod_info(m) or {}
            side = info.get("side")
            if side and side != "both":
                err("(pack)", "Boundless is side=%s - it must be installed on client and server" % side)
            if info.get("optional"):
                err("(pack)", "Boundless is an optional mod - questpacks vanish for players who disable it")


check_packwiz = check_pack  # old name, kept for callers


def binst_loader(filename):
    try:
        import boundless_install as binst
        return binst.loader_of(filename)
    except Exception:
        return ""


def check_game_dir(game_dir):
    """Runtime folders that must not ship in a pack, and the built-in questpack."""
    if not game_dir:
        return
    cfg = Path(game_dir) / "config" / "boundless"
    for sub in ("backups", "quest_state", "pins", "exports"):
        if (cfg / sub).exists():
            warn("(pack)", "config/boundless/%s is per-player/runtime data - delete it or add it to "
                 ".packwizignore so it does not ship" % sub)
    if (cfg / "questpacks" / "boundless").is_dir():
        note("(pack)", "config/boundless/questpacks/boundless is the editor's copy of the built-in "
             "vanilla questpack - ship it only on purpose")
    common = Path(game_dir) / "config" / "boundless-common.toml"
    builtin_on = True
    if common.is_file():
        m = re.search(r"enableBuiltinQuestPack\s*=\s*(true|false)", common.read_text(encoding="utf-8", errors="replace"))
        builtin_on = not (m and m.group(1) == "false")
    if builtin_on:
        note("(pack)", "the built-in vanilla questpack (category 'minecraft') is on - set "
             "UI.enableBuiltinQuestPack = false in config/boundless-common.toml if the pack replaces it")
    if common.is_file():
        check_common_config(common)


# boundless-common.toml as built by Config.class in boundless-1.21.1-neo-12.1
# (see references/config.md); "" is the top level
_COLORS = ("questWidgetTextColor descriptionTextColor descriptionTitleColor requiresTextColor submitTextColor "
           "collectTextColor killTextColor effectTextColor achieveTextColor observeTextColor biomeTextColor "
           "dimensionTextColor rewardTextColor completedTextColor incompleteTextColor unlockTextColor").split()
KNOWN_CONFIG = {
    "": {"disabledQuestCategories": list, "appliedQuestPacks": list, "disabledQuestPacks": list},
    "UI": dict({"pinnedQuestHudPosition": str, "hideQuestBookInInventory": bool,
                "questBookInventoryButtonPosition": str, "centerInventoryWithQuestPanel": bool,
                "hideCategoryHeader": bool, "filterDisplayMode": str, "disableCategories": bool,
                "showIdField": bool, "enableBuiltinQuestPack": bool, "hideQuestWidgetIcons": bool,
                "questTextScale": float, "questIconScale": float, "enableQuestSearchBox": bool,
                "expandTreeToggle": bool, "customBackgrounds": bool, "enableBackgroundThemes": bool,
                "stickyDescriptionHeaders": bool, "enableDescriptionColors": bool,
                "enableDescriptionReadMore": bool, "enableDescriptionTextWrapping": bool,
                "descriptionTextAlignment": str, "enableQuestToasts": bool},
               **{c: str for c in _COLORS}),
    "Functionality": {"disableQuestPinning": bool, "autoClaimQuestRewards": bool, "enableQuestRejecting": bool,
                      "enableQuestScrolls": bool, "quickEdit": bool, "multiLanguageQuests": bool,
                      "preferredLanguage": str, "questPackBackupInterval": str},
    "Gameplay": {"disableQuestBook": bool, "spawnWithQuestBook": bool},
    "Development": {"devMode": bool, "debugQuestLoading": bool, "debugUiPerformance": bool,
                    "debugNetworkTransfers": bool},
}


def check_common_config(path):
    """Unknown keys, keys in the wrong section and wrong types in boundless-common.toml."""
    where = "(config)"
    try:
        import tomllib
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except ModuleNotFoundError:
        return
    except Exception as e:
        err(where, "config/boundless-common.toml does not parse: %s" % e)
        return
    home = {k: sec for sec, keys in KNOWN_CONFIG.items() for k in keys}
    for sec, body in data.items():
        if isinstance(body, dict) and sec in KNOWN_CONFIG and sec:
            items = [(sec, k, v) for k, v in body.items()]
        elif isinstance(body, dict):
            warn(where, "config/boundless-common.toml: unknown section [%s] - Boundless ignores it" % sec)
            continue
        else:
            items = [("", sec, body)]
        for s, k, v in items:
            if k not in home:
                warn(where, "config/boundless-common.toml: unknown key %s%s - Boundless ignores it"
                     % (s + "." if s else "", k))
                continue
            if home[k] != s:
                warn(where, "config/boundless-common.toml: %s belongs in %s, not %s - Boundless ignores it here"
                     % (k, "[%s]" % home[k] if home[k] else "the top level", "[%s]" % s if s else "the top level"))
                continue
            want = KNOWN_CONFIG[s][k]
            ok = isinstance(v, want) and not (want is not bool and isinstance(v, bool)) \
                or (want is float and isinstance(v, int) and not isinstance(v, bool))
            if not ok:
                warn(where, "config/boundless-common.toml: %s should be %s, got %r" % (k, want.__name__, v))
            elif k == "devMode" and v:
                warn(where, "config/boundless-common.toml: devMode = true ships debug logging - turn it off")


# ------------------------------------------------------------------ check-ids

def _collect_ids(node, out, key=None):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("collect", "submit", "item", "acceptedItems", "icon"):
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, str) and x.strip() and "textures/" not in x:
                        out.append((k, x.strip()))
            elif isinstance(v, (dict, list)):
                _collect_ids(v, out, k)
    elif isinstance(node, list):
        for x in node:
            _collect_ids(x, out, key)


def check_ids(paths, graph):
    if not isinstance(graph, dict):
        print("error: quest_graph.json could not be loaded - cannot check IDs", file=sys.stderr)
        return 2
    inv = Inventory(graph)
    if not inv.vanilla_items:
        print("note: vanilla coverage incomplete - missing minecraft: IDs are reported as UNVERIFIED "
              "(rescan with a --vanilla-dir holding assets/minecraft/lang/en_us.json)")
    files = []
    for p in map(Path, paths):
        files.extend(sorted(p.rglob("*.json")) if p.is_dir() else [p])
    bad = unverified = 0
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print("ERROR %s: JSON parse error: %s" % (f, e))
            bad += 1
            continue
        found = []
        _collect_ids(data, found)
        for key, raw in sorted(set(found)):
            base, tag = bb.item_base(raw)
            k = inv.known("item_tag" if tag else "item", base)
            shown = ("#" if tag else "") + base
            if k is False:
                print("ERROR %s: %s %r not in pack inventory" % (f, key, shown))
                bad += 1
            elif k is None:
                why = " (jar_only: mod newer than the JEI export, recipe unverified)" if base in inv.jar_only else ""
                print("UNVERIFIED %s: %s %r%s" % (f, key, shown, why))
                unverified += 1
            elif not tag and is_junk(base, inv.colour_keep) and key != "icon":
                print("WARN  %s: %s %r matches the junk blacklist" % (f, key, shown))
    print("check-ids: %d file(s), %d unknown ID(s), %d unverified ID(s), %d inventory items"
          % (len(files), bad, unverified, len(inv.items)))
    return 1 if bad else 3 if unverified else 0


# ------------------------------------------------------------------ main

def game_dir_of(target, kind):
    p = Path(target).resolve()
    if kind != "instance":
        return None
    for cand in [p, p / "minecraft", p / ".minecraft"] + bb.rvn.game_dirs(p):
        if bb.questpacks_root(cand).is_dir():
            return cand
    if p.name == "questpacks":
        return p.parent.parent.parent
    return None


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Validate Boundless questpacks or a plan dir")
    ap.add_argument("target", help="game/pack dir (holds config/boundless/questpacks/), a questpacks/ "
                    "dir, or one questpack root such as a plan dir")
    ap.add_argument("graph", nargs="?", default=None, help="quest_graph.json from pack_graph.py")
    ap.add_argument("-o", "--out", default=None, help="write the full report JSON here")
    ap.add_argument("--check-ids", nargs="+", default=None, metavar="FILE_OR_DIR",
                    help="draft-time check: verify item IDs in the given files against the graph, then exit")
    ap.add_argument("--include-disabled", action="store_true",
                    help="also validate questpacks whose pack.json says enabled=false")
    args = ap.parse_args()

    if args.check_ids and not args.graph and Path(args.target).is_file():
        args.graph = args.target
    graph = None
    if args.graph:
        try:
            graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
            if not isinstance(graph, dict):
                warn("(graph)", "%s is not a JSON object" % args.graph)
                graph = None
        except Exception as e:
            warn("(graph)", "could not load %s: %s" % (args.graph, e))
    elif args.check_ids:
        print("error: --check-ids needs a quest_graph.json", file=sys.stderr)
        return 2
    if args.check_ids:
        return check_ids(args.check_ids, graph)

    book = bb.load_book(args.target, include_disabled=args.include_disabled)
    if book.kind == "none":
        print("error: no Boundless questpack under %r (expected config/boundless/questpacks/<pack>/ "
              "or a questpack root with data/<ns>/quests/)" % args.target, file=sys.stderr)
        return 2
    game_dir = game_dir_of(args.target, book.kind)
    for p in book.packs:
        print("questpack: %s | %s%s" % (p["name"], p["root"], "" if p["enabled"] else " | DISABLED (pack.json)"))
        if p["meta"] is None:
            note("questpack %s" % p["name"], "no boundless/pack.json - enabled by default; add one with a description")
    print("loaded: %d quests | %d categories | %d sub-categories"
          % (len(book.quests), len(book.categories), len(book.subcategories)))

    inv = Inventory(graph)
    if graph is None:
        warn("(graph)", "no quest_graph.json given - ID, inventory and tier checks skipped")
    else:
        b = graph.get("boundless")
        if b is None:
            warn("(graph)", "graph has no boundless section (built by qg-questlog's scanner?) - rerun "
                 "qg-boundless/scripts/pack_graph.py")
        elif not b.get("jar"):
            err("(graph)", "Boundless: Quests is not among the scanned mods - these questpacks will not load "
                "(packwiz modrinth add boundless-quests)")
        else:
            print("boundless mod: %s (v%s)" % (b["jar"], b.get("version") or "?"))
        reward_audit(book, inv)
        check_pack(book, graph, args.target)
    check_game_dir(game_dir)
    check_book(book, inv, game_dir)

    for w in warnings:
        print("WARN  " + w)
    for n in notes:
        print("NOTE  " + n)
    for e in errors:
        print("ERROR " + e)
    print("result: %d error(s), %d warning(s), %d note(s)" % (len(errors), len(warnings), len(notes)))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({"errors": errors, "warnings": warnings, "notes": notes},
                                             indent=2), encoding="utf-8")
        print("report -> %s" % args.out)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
