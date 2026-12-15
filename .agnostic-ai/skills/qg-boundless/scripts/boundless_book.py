#!/usr/bin/env python3
"""Load Boundless: Quests questpacks from disk exactly the way the mod does.

Shared by validate.py, render_book.py and discover.py. Stdlib only.

The rules mirror Boundless 1.21.1-neo-12.1 (`quest/QuestData.java`):

* An instance questpack is a folder `<game>/config/boundless/questpacks/<pack>/`
  holding `boundless/pack.json` (optional; `{"boundless": {"enabled": false}}`
  turns it off) and `data/<namespace>/quests/`. Without a `data/` folder the
  mod also accepts `<pack>/quests/` and `<pack>/<namespace>/quests/`.
* Under `quests/`: `categories/*.json` are categories, `sub-category/`,
  `subcategories/`, `sub_category/`, `subcategory/` hold sub-categories, and
  every other `*.json` (any depth) is a quest. `example.json` and
  `_example.json` are ignored.
* A quest's ID is its `"id"` field, else its file name without `.json`. IDs
  are global across every loaded questpack and the built-in pack: a second
  quest with the same ID silently replaces the first.
* Quests are listed in source-path order (`quests/<relative path>`, lower
  case), so file-name prefixes (`010-`, `020-`) set the order on screen.

`normalize_quest()` turns one quest JSON into the runtime model (targets and
rewards with their real kinds), and reports what the mod would silently drop.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import riven_resolve as rvn  # shared; locates a Riven pack's overrides/ game folders

SUBCATEGORY_DIRS = ("sub-category", "subcategories", "sub_category", "subcategory")
IGNORED_FILES = ("example.json", "_example.json")
# Plan-progress values for the optional "status" key (the mod ignores it).
STATUS_VALUES = ("planned", "written", "validated", "tested")

QUEST_KEYS = {
    "id", "name", "icon", "description", "translations", "media", "dependencies",
    "incompatible_dependencies", "optional", "repeatable", "auto_complete", "autoComplete",
    "lock_after_dependency", "lockAfterDependency", "hiddenUnderDependency",
    "hidden_under_dependency", "reward", "type", "completion", "category", "sub-category",
    "sub_category", "subCategory", "tree_x", "tree_y", "tree_background", "tree_origin",
    "import_warnings", "status",
}
CATEGORY_KEYS = {
    "id", "icon", "name", "translations", "nameTranslations", "order", "exclude_from_all",
    "dependency", "auto_complete", "autoComplete", "layout", "background",
    "background_tile_scale", "background_darkening", "background_darkening_opacity",
    "stickers", "status", "reward_profile",
}
SUBCATEGORY_KEYS = {
    "id", "category", "icon", "name", "translations", "nameTranslations", "order",
    "default_open", "defaultOpen", "status",
}
REWARD_KEYS = {
    "items", "item", "acceptedItems", "command", "commands", "functions", "lootTable",
    "lootTables", "advancement", "advancements", "toast", "toasts", "exp", "count",
}
TREE_BACKGROUNDS = ("square", "circle", "diamond", "rounded_square")
EXP_TYPES = ("points", "levels", "levelup", "levelup_levels")

# Description formatting: "/" followed by one of these letters is a style
# token (QuestTextFormatting): w=aqua r=red g=green b=blue y=yellow o=gold
# a=gray p=purple, l=bold i=italic e=obfuscated h=pulsing highlight, x=reset.
FORMAT_TOKEN = re.compile(r"/([wrgbyoapxliehWRGBYOAPXLIEH])")
# Descriptions (details panel) also honour vanilla codes with `&` or `\u00a7`:
# 0-9 a-f colours, k obfuscated, l bold, m strike, n underline, o italic,
# r reset, and `&x&R&R&G&G&B&B` hex colours.
VANILLA_TOKEN = re.compile(r"[&\u00a7]([0-9a-fA-Fk-oK-OrRxX])")


# ------------------------------------------------------------------ helpers

def as_bool(value, default=False):
    """Boundless parseBoolFlexible: booleans, or Boolean.parseBoolean(string)."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (str, int, float)):
        return str(value).strip().lower() == "true"
    return default


def is_bool_like(value):
    return isinstance(value, bool) or (
        isinstance(value, str) and value.strip().lower() in ("true", "false"))


def as_int(value, default):
    """Boundless parseIntFlexible: numbers, or Integer.parseInt(string)."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def opt_str(obj, key):
    value = obj.get(key) if isinstance(obj, dict) else None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    return None


def accepted_ids(obj, list_key, single_key):
    """readAcceptedIds: list key first, then the single key (string or list)."""
    out = []
    for key in (list_key, single_key):
        if not key or key not in obj:
            continue
        value = obj[key]
        values = value if isinstance(value, list) else [value]
        for v in values:
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                v = str(v).strip()
                if v and v not in out:
                    out.append(v)
    return out


def strip_components(item_id):
    """`ns:id{...}` / `#ns:tag[...]` -> (`ns:id` or `#ns:tag`, components)."""
    s = str(item_id).strip()
    cut = [i for i in (s.find("{"), s.find("[")) if i >= 0]
    if cut:
        return s[: min(cut)].strip(), s[min(cut):].strip()
    return s, ""


def item_base(item_id):
    """Bare registry ID (no `#`, no components, `minecraft:` defaulted)."""
    base, _ = strip_components(item_id)
    tag = base.startswith("#")
    base = base[1:].strip() if tag else base
    if base and ":" not in base:
        base = "minecraft:" + base
    return base.lower(), tag


def iter_format_tokens(text):
    for m in FORMAT_TOKEN.finditer(text or ""):
        yield m.start(), m.group(0)


def iter_vanilla_tokens(text):
    for m in VANILLA_TOKEN.finditer(text or ""):
        yield m.start(), m.group(0)


def strip_format(text):
    return VANILLA_TOKEN.sub("", FORMAT_TOKEN.sub("", text or ""))


# ------------------------------------------------------------------ discovery

def is_questpack_dir_name(name):
    lower = name.lower()
    return bool(name) and not name.startswith(".") and not lower.endswith(
        (".upload", ".tmp", ".temp"))


def questpacks_root(game_dir):
    return Path(game_dir) / "config" / "boundless" / "questpacks"


def is_questpack(path):
    p = Path(path)
    if not p.is_dir():
        return False
    if (p / "boundless" / "pack.json").is_file():
        return True
    data = p / "data"
    if data.is_dir():
        return any((ns / "quests").is_dir() for ns in data.iterdir() if ns.is_dir())
    if (p / "quests").is_dir():
        return True
    return any((ns / "quests").is_dir() for ns in p.iterdir() if ns.is_dir())


def find_questpacks(target):
    """Questpack roots under a game dir, a questpacks/ dir, or a questpack itself.

    Returns (packs, kind) with kind "instance" (found under
    config/boundless/questpacks/) or "questpack" (target is one questpack, e.g.
    a plan dir) or "none".
    """
    p = Path(target)
    for cand in (p, p / "minecraft", p / ".minecraft"):
        root = questpacks_root(cand)
        if root.is_dir():
            packs = sorted(d for d in root.iterdir()
                           if d.is_dir() and is_questpack_dir_name(d.name))
            return packs, "instance"
    # a Riven pack keeps the live book under overrides/{common,client,server}/config
    found = {}
    for cand in rvn.game_dirs(p):
        root = questpacks_root(cand)
        if root.is_dir():
            for d in sorted(root.iterdir()):
                if d.is_dir() and is_questpack_dir_name(d.name):
                    found.setdefault(d.name, d)
    if found:
        return sorted(found.values()), "instance"
    if p.name == "questpacks" and p.is_dir():
        return sorted(d for d in p.iterdir() if d.is_dir() and is_questpack_dir_name(d.name)), "instance"
    if is_questpack(p):
        return [p], "questpack"
    return [], "none"


def pack_meta(root):
    """(enabled, description, meta path or None) from boundless/pack.json or pack.mcmeta."""
    root = Path(root)
    for path in (root / "boundless" / "pack.json", root / "pack.mcmeta"):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return True, "", path
        enabled = True
        b = data.get("boundless") if isinstance(data, dict) else None
        if isinstance(b, dict) and "enabled" in b:
            enabled = as_bool(b["enabled"], True)
        desc = ((data.get("pack") or {}).get("description") if isinstance(data, dict) else "") or ""
        return enabled, str(desc), path
    return True, "", None


def quest_roots(pack_root):
    """[(namespace, quests_dir)] the way loadModQuestPackData walks a pack."""
    root = Path(pack_root)
    data = root / "data"
    out = []
    if data.is_dir():
        for ns in sorted(data.iterdir()):
            if ns.is_dir() and (ns / "quests").is_dir():
                out.append((normalize_namespace(ns.name), ns / "quests"))
        return out
    if (root / "quests").is_dir():
        out.append((normalize_namespace(root.name), root / "quests"))
    for ns in sorted(root.iterdir()) if root.is_dir() else []:
        if ns.is_dir() and (ns / "quests").is_dir():
            out.append((normalize_namespace(ns.name), ns / "quests"))
    return out


def normalize_namespace(raw):
    s = re.sub(r"[^a-z0-9_.-]", "_", (raw or "").strip().lower())
    return s or "boundless_pack"


def _is_subcategory_rel(rel):
    return any(("/%s/" % d) in ("quests/" + rel).lower() for d in SUBCATEGORY_DIRS)


class Book:
    """Everything loaded from one or more questpacks."""

    def __init__(self):
        self.packs = []          # [{root, name, enabled, description, meta}]
        self.quests = {}         # id -> record
        self.categories = {}     # id -> record
        self.subcategories = {}  # "category::id" -> record
        self.broken = []         # [(file, message)]
        self.duplicates = []     # [(kind, id, kept_file, dropped_file)]

    def quest_list(self):
        return sorted(self.quests.values(), key=lambda r: r["sort_key"])


def _read(path, book):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        book.broken.append((str(path), "JSON parse error: %s" % e))
        return None
    if not isinstance(data, dict):
        book.broken.append((str(path), "not a JSON object - the mod skips it"))
        return None
    return data


def load_book(target, include_disabled=False):
    """Load every questpack found at `target` into one Book (game semantics)."""
    packs, kind = find_questpacks(target)
    book = Book()
    book.kind = kind
    for root in packs:
        enabled, desc, meta = pack_meta(root)
        book.packs.append({"root": root, "name": root.name, "enabled": enabled,
                           "description": desc, "meta": meta})
        if not enabled and not include_disabled:
            continue
        for ns, qroot in quest_roots(root):
            _load_quest_root(book, root, ns, qroot)
    return book


def _load_quest_root(book, pack_root, ns, qroot):
    cat_dir = qroot / "categories"
    for f in sorted(cat_dir.glob("*.json")) if cat_dir.is_dir() else []:
        data = _read(f, book)
        if data is None:
            continue
        cid = opt_str(data, "id")
        if not cid or not cid.strip():
            book.broken.append((str(f), "category has no \"id\" - the mod skips it"))
            continue
        rec = {"id": cid, "data": data, "file": f, "pack": pack_root.name, "namespace": ns}
        if cid in book.categories:
            book.duplicates.append(("category", cid, str(book.categories[cid]["file"]), str(f)))
        book.categories[cid] = rec
    for dname in SUBCATEGORY_DIRS:
        sdir = qroot / dname
        for f in sorted(sdir.glob("*.json")) if sdir.is_dir() else []:
            data = _read(f, book)
            if data is None:
                continue
            sid = opt_str(data, "id")
            if not sid or not sid.strip():
                book.broken.append((str(f), "sub-category has no \"id\" - the mod skips it"))
                continue
            cat = opt_str(data, "category") or ""
            key = "%s::%s" % (cat, sid)
            rec = {"id": sid, "category": cat, "data": data, "file": f,
                   "pack": pack_root.name, "namespace": ns,
                   "sort_key": f.name.lower()}
            if key in book.subcategories:
                book.duplicates.append(("sub-category", key, str(book.subcategories[key]["file"]), str(f)))
            book.subcategories[key] = rec
    for f in sorted(qroot.rglob("*.json")):
        rel = f.relative_to(qroot).as_posix()
        if rel.startswith("categories/") or _is_subcategory_rel(rel):
            continue
        if rel.lower().rsplit("/", 1)[-1] in IGNORED_FILES:
            continue
        data = _read(f, book)
        if data is None:
            continue
        qid = opt_str(data, "id")
        if not qid or not qid.strip():
            qid = f.stem
        source = "quests/" + rel
        rec = {"id": qid, "data": data, "file": f, "pack": pack_root.name,
               "namespace": ns, "source": source, "sort_key": source.lower()}
        rec.update(normalize_quest(data))
        if qid in book.quests:
            book.duplicates.append(("quest", qid, str(book.quests[qid]["file"]), str(f)))
        book.quests[qid] = rec


# ------------------------------------------------------------------ quest model

def dependencies(data):
    value = data.get("dependencies")
    if isinstance(value, list):
        out = []
        for v in value:
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                v = str(v)
                if v.strip() and v not in out:
                    out.append(v)
        return out
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        v = str(value)
        return [v] if v.strip() else []
    return []


def string_list(data, key):
    value = data.get(key)
    if not isinstance(value, list):
        return []
    out = []
    for v in value:
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            v = str(v).strip()
            if v and v not in out:
                out.append(v)
    return out


def _target(kind, ids, count=1, hint="", raw=None):
    return {"kind": kind, "ids": ids, "count": max(1, count), "hint": hint or "", "raw": raw}


def _count(o, problems, label):
    if "count" not in o:
        return 1
    c = o["count"]
    if isinstance(c, bool) or not isinstance(c, (int, float, str)):
        problems.append((label, "count must be a number - the whole quest fails to load"))
        return 1
    if isinstance(c, str):
        try:
            return int(c.strip())
        except ValueError:
            problems.append((label, "count %r is not a number - the whole quest fails to load" % c))
            return 1
    return int(c)


def _str_value(o, key, problems, label):
    v = o.get(key)
    if isinstance(v, (dict, list)) or v is None:
        problems.append((label, "%r must be a string - the whole quest fails to load" % key))
        return ""
    return str(v)


def _parse_new_target(o, label, problems):
    """parseNewFormatTarget (the `completion.complete[]` form the editor writes)."""
    if "collect" in o:
        ids = accepted_ids(o, "acceptedItems", "collect")
        c = _count(o, problems, label)
        return _target("item", ids, c, raw=o) if ids else None
    if "submit" in o:
        ids = accepted_ids(o, "acceptedItems", "submit")
        c = _count(o, problems, label)
        return _target("submit", ids, c, raw=o) if ids else None
    if "kill" in o:
        ids = accepted_ids(o, "acceptedMobs", "kill")
        c = _count(o, problems, label)
        return _target("entity", ids, c, raw=o) if ids else None
    if "achieve" in o or "advancement" in o:
        key = "advancement" if "advancement" in o else "achieve"
        return _target("advancement", [_str_value(o, key, problems, label)], raw=o)
    for kind in ("effect", "observe", "biome", "dimension"):
        if kind in o:
            return _target(kind, [_str_value(o, kind, problems, label)], raw=o)
    if "check" in o:
        v = o.get("check")
        text = str(v) if isinstance(v, (str, int, float, bool)) else ""
        if not text.strip() or text.strip().lower() == "true":
            text = "Understand"
        return _target("check", [text], raw=o)
    if "xp" in o:
        mode = _str_value(o, "xp", problems, label)
        return _target("xp", [mode], _count(o, problems, label), raw=o)
    if "levelup_level" in o:
        v = o.get("levelup_level")
        n = as_int(v, None)
        if n is None:
            n = _count(o, problems, label)
        return _target("levelup_level", ["level"], n, raw=o)
    if "field" in o:
        value = _str_value(o, "field", problems, label)
        hint = o.get("field_text", o.get("fieldText", ""))
        return _target("field", [value], 1, str(hint or ""), raw=o)
    return None


def _parse_legacy_target(o, label, problems):
    """parseTargetObject (old `completion: [...]` / `completion.targets[]`)."""
    if "submit" in o:
        ids = accepted_ids(o, "acceptedItems", "submit")
        return _target("submit", ids, _count(o, problems, label), raw=o) if ids else None
    if "item" in o:
        ids = accepted_ids(o, "acceptedItems", "item")
        return _target("item", ids, _count(o, problems, label), raw=o) if ids else None
    if "entity" in o:
        ids = accepted_ids(o, "acceptedMobs", "entity")
        return _target("entity", ids, _count(o, problems, label), raw=o) if ids else None
    if "kill" in o or "acceptedMobs" in o:
        ids = accepted_ids(o, "acceptedMobs", "kill")
        return _target("entity", ids, _count(o, problems, label), raw=o) if ids else None
    return _parse_new_target(o, label, problems)


def parse_completion(data):
    """(targets, format, problems). format: complete | legacy | none."""
    el = data.get("completion")
    problems = []
    targets = []
    if el is None:
        return targets, "none", problems
    if isinstance(el, dict) and isinstance(el.get("complete"), list):
        for i, o in enumerate(el["complete"]):
            label = "completion.complete[%d]" % i
            if not isinstance(o, dict):
                problems.append((label, "is not an object - ignored"))
                continue
            t = _parse_new_target(o, label, problems)
            if t is None:
                problems.append((label, "has no recognised objective key - the mod drops it"))
            else:
                t["label"] = label
                targets.append(t)
        return targets, "complete", problems
    if isinstance(el, list):
        for i, o in enumerate(el):
            label = "completion[%d]" % i
            if isinstance(o, dict):
                t = _parse_legacy_target(o, label, problems)
                if t is None:
                    problems.append((label, "has no recognised objective key - the mod drops it"))
                else:
                    t["label"] = label
                    targets.append(t)
        return targets, "legacy", problems
    if isinstance(el, dict):
        if isinstance(el.get("targets"), list):
            for i, o in enumerate(el["targets"]):
                label = "completion.targets[%d]" % i
                if isinstance(o, dict):
                    t = _parse_legacy_target(o, label, problems)
                    if t is None:
                        problems.append((label, "has no recognised objective key - the mod drops it"))
                    else:
                        t["label"] = label
                        targets.append(t)
            return targets, "legacy", problems
        t = _parse_legacy_target(el, "completion", problems)
        if t is not None:
            t["label"] = "completion"
            targets.append(t)
        else:
            problems.append(("completion", "has no recognised objective - the quest has no objectives"))
        return targets, "legacy", problems
    problems.append(("completion", "must be an object with a \"complete\" list"))
    return targets, "none", problems


def _reward_item(r, problems, label):
    ids = accepted_ids(r, "acceptedItems", "item")
    c = r.get("count", 1)
    count = c if isinstance(c, int) and not isinstance(c, bool) else 1
    if "count" in r and not (isinstance(c, int) and not isinstance(c, bool)):
        problems.append((label, "count must be an integer (non-numbers count as 1)"))
    if not ids:
        problems.append((label, "item reward without \"item\" - ignored"))
        return None
    return {"ids": ids, "count": max(1, count), "label": label}


def _titled(entry, key, label, problems):
    if isinstance(entry, (str, int, float)) and not isinstance(entry, bool):
        v = str(entry).strip()
        return {key: v, "icon": "", "title": "", "label": label} if v else None
    if isinstance(entry, dict):
        v = opt_str(entry, key)
        if v and v.strip():
            return {key: v, "icon": opt_str(entry, "icon") or "",
                    "title": opt_str(entry, "title") or "", "label": label}
        problems.append((label, "has no %r - ignored" % key))
    return None


def parse_rewards(data):
    """Runtime reward model: (rewards dict, problems)."""
    el = data.get("reward")
    problems = []
    rw = {"items": [], "commands": [], "functions": [], "loot_tables": [],
          "advancements": [], "toasts": [], "exp_type": "", "exp_amount": 0}
    if el is None:
        return rw, problems
    if isinstance(el, str):
        if el.strip():
            rw["commands"].append({"command": el, "icon": "", "title": "", "label": "reward"})
            problems.append(("reward", "a plain string reward runs as a command"))
        return rw, problems
    if isinstance(el, list):
        for i, r in enumerate(el):
            if isinstance(r, dict):
                it = _reward_item(r, problems, "reward[%d]" % i)
                if it:
                    rw["items"].append(it)
        problems.append(("reward", "array form is legacy - use {\"items\": [...]}"))
        return rw, problems
    if not isinstance(el, dict):
        problems.append(("reward", "must be an object - ignored"))
        return rw, problems
    if isinstance(el.get("items"), list):
        for i, r in enumerate(el["items"]):
            if isinstance(r, dict):
                it = _reward_item(r, problems, "reward.items[%d]" % i)
                if it:
                    rw["items"].append(it)
    elif "item" in el:
        it = _reward_item(el, problems, "reward")
        if it:
            rw["items"].append(it)
    if isinstance(el.get("command"), (str, int, float)) and str(el["command"]).strip():
        rw["commands"].append({"command": str(el["command"]), "icon": "", "title": "", "label": "reward.command"})
    for key, out, field in (("commands", "commands", "command"), ("functions", "functions", "function"),
                            ("lootTables", "loot_tables", "lootTable"),
                            ("advancements", "advancements", "advancement")):
        value = el.get(key)
        if value is None:
            continue
        if not isinstance(value, list):
            problems.append(("reward.%s" % key, "must be a list - ignored"))
            continue
        for i, entry in enumerate(value):
            if key == "lootTables" and not isinstance(entry, (dict, str)):
                continue
            rec = _titled(entry, field, "reward.%s[%d]" % (key, i), problems)
            if rec:
                rw[out].append(rec)
    if isinstance(el.get("lootTable"), (str,)) and el["lootTable"].strip():
        rw["loot_tables"].append({"lootTable": el["lootTable"], "icon": "", "title": "", "label": "reward.lootTable"})
    if isinstance(el.get("advancement"), str) and el["advancement"].strip():
        rw["advancements"].append({"advancement": el["advancement"], "label": "reward.advancement"})
    toasts = []
    if isinstance(el.get("toast"), dict):
        toasts.append(("reward.toast", el["toast"]))
    if isinstance(el.get("toasts"), list):
        toasts += [("reward.toasts[%d]" % i, t) for i, t in enumerate(el["toasts"]) if isinstance(t, dict)]
    for label, t in toasts:
        title, desc, icon = (opt_str(t, k) or "" for k in ("title", "description", "icon"))
        if title.strip() or desc.strip() or icon.strip():
            rw["toasts"].append({"title": title, "description": desc, "icon": icon, "label": label})
    if isinstance(el.get("exp"), (str, int, float)) and not isinstance(el.get("exp"), bool):
        rw["exp_type"] = str(el["exp"])
    c = el.get("count")
    if isinstance(c, (int, float)) and not isinstance(c, bool):
        rw["exp_amount"] = max(0, int(c))
    return rw, problems


def has_exp(rw):
    return bool(rw["exp_type"].strip()) and rw["exp_amount"] > 0


def reward_count(rw):
    return (len(rw["items"]) + len(rw["commands"]) + len(rw["functions"]) + len(rw["loot_tables"])
            + len(rw["advancements"]) + len(rw["toasts"]) + (1 if has_exp(rw) else 0))


def normalize_quest(data):
    """Runtime fields of one quest JSON (the mod's defaults applied)."""
    targets, fmt, cproblems = parse_completion(data)
    rewards, rproblems = parse_rewards(data)
    deps = dependencies(data)
    lock_after = as_bool(data.get("lock_after_dependency", data.get("lockAfterDependency")), False)
    incompatible = string_list(data, "incompatible_dependencies")
    if lock_after and not incompatible:
        incompatible = list(deps)
    sub = None
    for key in ("sub-category", "sub_category", "subCategory"):
        v = opt_str(data, key)
        if v is not None:
            sub = v
            break
    quest_type = opt_str(data, "type") or "collection"
    submission = quest_type.lower() in ("submission", "submit")
    for t in targets:
        t["consumed"] = t["kind"] in ("submit", "xp") or (submission and t["kind"] == "item")
    category = opt_str(data, "category")
    return {
        "name": opt_str(data, "name") or "",
        "category": category if category and category.strip() else "misc",
        "category_given": bool(category and category.strip()),
        "subcategory": sub or "",
        "deps": deps,
        "incompatible": incompatible,
        "lock_after": lock_after,
        "optional": as_bool(data.get("optional"), False),
        "repeatable": as_bool(data.get("repeatable"), False),
        "auto_complete": as_bool(data.get("auto_complete", data.get("autoComplete")), False),
        "hidden_under_dep": as_bool(data.get("hiddenUnderDependency", data.get("hidden_under_dependency")), False),
        "type": quest_type,
        "targets": targets,
        "completion_format": fmt,
        "completion_problems": cproblems,
        "rewards": rewards,
        "reward_problems": rproblems,
        "tree_x": as_int(data.get("tree_x"), -1),
        "tree_y": as_int(data.get("tree_y"), -1),
    }


def required_deps(rec):
    """Dependencies that must be claimed (incompatible ones must NOT be completed)."""
    return [d for d in rec["deps"] if d not in rec["incompatible"]]


def target_items(rec):
    """Item / tag IDs named by item, submit targets (components stripped)."""
    out = []
    for t in rec["targets"]:
        if t["kind"] in ("item", "submit"):
            for i in t["ids"]:
                out.append(strip_components(i)[0])
    return out


def reward_items(rec):
    """[(item ID without components, label)] for every item reward."""
    out = []
    for r in rec["rewards"]["items"]:
        for i in r["ids"]:
            out.append((strip_components(i)[0], r["label"]))
    return out


def describe_target(t, names=None):
    names = names or {}

    def nm(i):
        base = strip_components(i)[0]
        return names.get(base, base)

    kind, ids, n = t["kind"], t["ids"], t["count"]
    alt = " or ".join(nm(i) for i in ids)
    if kind == "item":
        return "%s %dx %s" % ("Submit" if t.get("consumed") else "Have", n, alt)
    if kind == "submit":
        return "Submit %dx %s" % (n, alt)
    if kind == "entity":
        return "Kill %dx %s" % (n, alt)
    if kind == "advancement":
        return "Advancement %s" % alt
    if kind == "effect":
        return "Have effect %s" % alt
    if kind == "observe":
        return "Look at %s" % alt
    if kind == "biome":
        return "Visit biome %s" % alt
    if kind == "dimension":
        return "Enter %s" % alt
    if kind == "check":
        return "Tick: %s" % alt
    if kind == "xp":
        return "%s %d XP %s" % ("Spend", n, ids[0] if ids else "points")
    if kind == "levelup_level":
        return "Reach LevelUp level %d" % n
    if kind == "field":
        return "Type the answer%s" % (" (%s)" % t["hint"] if t.get("hint") else "")
    return kind


def describe_rewards(rw, names=None):
    names = names or {}
    out = []
    for r in rw["items"]:
        ids = [names.get(strip_components(i)[0], strip_components(i)[0]) for i in r["ids"]]
        out.append("%dx %s" % (r["count"], ids[0] if len(ids) == 1 else "random of " + "/".join(ids)))
    if has_exp(rw):
        out.append("%d %s" % (rw["exp_amount"], {"points": "XP", "levels": "levels"}.get(
            rw["exp_type"], rw["exp_type"] + " XP")))
    for c in rw["commands"]:
        out.append("command: %s" % (c["title"] or c["command"]))
    for f in rw["functions"]:
        out.append("function: %s" % (f["title"] or f["function"]))
    for lt in rw["loot_tables"]:
        out.append("loot: %s" % (lt["title"] or lt["lootTable"]))
    for a in rw["advancements"]:
        out.append("advancement: %s" % a["advancement"])
    for t in rw["toasts"]:
        out.append("toast: %s" % (t["title"] or t["description"]))
    return out
