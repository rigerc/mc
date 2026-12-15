#!/usr/bin/env python3
"""Render a Questlog quest book or a draft plan as a self-contained HTML page.

Used for workflow step 5 (plan sign-off) and step 8 (visual review before
/ql reload). Stdlib-only, no server, no mod required.

Usage:
    python3 render_book.py <plan-dir> [-o out.html] [--graph quest_graph.json]
    python3 render_book.py <instance-or-config-dir> [-o out.html] [--graph quest_graph.json]
    python3 render_book.py <legacy-plan.json> [-o out.html]   # deprecated

Modes:
  plan dir   - a draft plan committed as real Questlog JSON:
               <dir>/chapters/*.json + <dir>/quests/**/*.json (e.g.
               quests/questlog/<pack>/). Rendered exactly like a book, plus the
               optional per-file "status" key (planned -> written -> validated
               -> tested) as a badge on every quest and chapter.
  book dir   - a real config/questlog/ book (same files, same rendering).
  plan.json  - DEPRECATED custom one-file plan schema (top-level "chapters"
               list whose entries carry a "quests" list). Read-only leftover
               support so an old local file still previews; new plans use the
               plan dir above.

A plan dir is recognised by its path (under quests/questlog/) or as a directory
that holds chapters/ and/or quests/ but is not a config/questlog book. A single
real quest or chapter JSON is not a plan; pass its directory.

Output defaults: plan dir under quests/questlog/<pack>/ ->
quests/.work/<pack>/plan_preview.html (never inside the committed plan dir);
other plan dir -> <dir>/plan_preview.html; book -> <questlog>/book_preview.html;
legacy plan.json -> plan.html beside it.
Exit 0 on success, 2 on usage error.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

# Reuse book loading when available (same folder). Fallback keeps script standalone.
sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I does not add the script dir
try:
    from validate import find_questlog_dir, load_book, norm_type
except Exception:  # pragma: no cover
    def norm_type(t):
        t = (t or "questlog:item")
        return t if ":" in t else "questlog:" + t

    def find_questlog_dir(target):
        p = Path(target)
        try:
            import riven_resolve as rvn
            riven_cfgs = [d / "config" for d in rvn.game_dirs(p)]
        except Exception:
            riven_cfgs = []
        for cand in (p, p / "config", p / "minecraft" / "config", p / ".minecraft" / "config", *riven_cfgs):
            if (cand / "questlog").is_dir():
                return cand / "questlog"
        if p.is_dir() and ((p / "quests").is_dir() or (p / "chapters").is_dir()):
            return p
        return None

    def load_book(qdir):
        quests, chapters, broken = {}, {}, []
        qroot = qdir / "quests"
        for f in sorted(qroot.rglob("*.json")) if qroot.is_dir() else []:
            qid = "questlog:" + f.relative_to(qroot).with_suffix("").as_posix()
            try:
                quests[qid] = json.loads(f.read_text(encoding="utf-8"))
            except Exception as e:
                broken.append({"id": qid, "file": str(f), "error": str(e)})
        croot = qdir / "chapters"
        for f in sorted(croot.glob("*.json")) if croot.is_dir() else []:
            cid = "questlog:" + f.stem
            try:
                chapters[cid] = json.loads(f.read_text(encoding="utf-8"))
            except Exception as e:
                broken.append({"id": cid, "file": str(f), "error": str(e)})
        return quests, chapters, broken


def load_book_with_broken(qdir):
    """Return (quests, chapters, broken_list) where broken_list has id/file/error."""
    # validate.load_book returns broken as strings; normalize.
    out = load_book(qdir)
    if len(out) == 3:
        quests, chapters, broken = out
        norm = []
        for b in broken:
            if isinstance(b, dict):
                norm.append(b)
            else:
                # "questlog:foo: JSON parse error: ..." or "chapter questlog:x: ..."
                m = re.match(r"(chapter\s+)?(questlog:[^:]+(?::[^:]+)*?):\s*(.*)", str(b))
                if m:
                    norm.append({"id": m.group(2), "file": "", "error": m.group(3)})
                else:
                    norm.append({"id": "unknown", "file": "", "error": str(b)})
        # validate.load_book() only returns strings; but broken quest files
        # are silently dropped from quests there. Re-scan to surface broken quest cards.
        qroot = qdir / "quests"
        seen = {b.get("id") for b in norm} | set(quests.keys())
        for f in sorted(qroot.rglob("*.json")) if qroot.is_dir() else []:
            qid = "questlog:" + f.relative_to(qroot).with_suffix("").as_posix()
            if qid in seen:
                continue
            try:
                json.loads(f.read_text(encoding="utf-8"))
            except Exception as e:
                norm.append({"id": qid, "file": str(f), "error": str(e)})
                seen.add(qid)
        # dedupe by id
        dedup = []
        seen = set()
        for b in norm:
            bid = b.get("id")
            if bid in seen:
                continue
            seen.add(bid); dedup.append(b)
        return quests, chapters, dedup
    return out


def qid(s):
    if not s:
        return s
    s = str(s)
    return s if ":" in s else "questlog:" + s


def short_id(s):
    s = qid(s) or ""
    return s.split(":", 1)[1] if ":" in s else s


def human_item(item_id, graph):
    if not isinstance(item_id, str):
        return str(item_id)
    name = None
    if graph:
        name = (graph.get("display_names") or {}).get(item_id)
        if not name:
            # try lang-style keys nested by namespace? graph stores flat map
            pass
    if not name:
        # minecraft:oak_log / #minecraft:logs / mod:foo_bar
        raw = item_id.lstrip("#")
        raw = raw.split(":", 1)[1] if ":" in raw else raw
        name = raw.replace("_", " ").strip().title() or item_id
    if item_id.startswith("#"):
        name = "any " + name
    return name


def fmt_count(n):
    try:
        n = int(n)
    except Exception:
        return str(n)
    return str(n)


def human_objective(obj, graph):
    if isinstance(obj, str):
        return human_objective(parse_compact_objective(obj), graph)
    if not isinstance(obj, dict):
        return str(obj)
    t = norm_type(obj.get("type", "questlog:item_obtain")).split(":", 1)[1]
    name = obj.get("name")
    # build default
    amt = obj.get("required_amount", obj.get("count"))
    item = obj.get("item") or obj.get("block")
    entity = obj.get("entity")
    dim = obj.get("dimension")
    biome = obj.get("biome")
    struct = obj.get("structure")
    adv = obj.get("advancement")
    stat = obj.get("stat")
    quest = obj.get("quest")
    label = None
    def qty(s):
        return ("%s× %s" % (fmt_count(amt), s)) if amt and int(amt) != 1 else s
    if t in ("item_obtain", "item_craft", "item_use", "item_drop", "item_equip"):
        verbs = {"item_obtain": "Obtain", "item_craft": "Craft", "item_use": "Use",
                 "item_drop": "Drop", "item_equip": "Equip"}
        label = "%s %s" % (verbs.get(t, t), qty(human_item(item, graph))) if item else t
        if t == "item_equip" and obj.get("slot"):
            label += " (%s)" % obj["slot"]
    elif t in ("block_mine", "block_place", "block_interact", "trample"):
        verbs = {"block_mine": "Mine", "block_place": "Place", "block_interact": "Interact with", "trample": "Trample"}
        label = "%s %s" % (verbs.get(t, t), qty(human_item(item, graph))) if item else t
    elif t in ("entity_kill", "entity_death", "entity_tame", "entity_breed", "entity_approach"):
        verbs = {"entity_kill": "Kill", "entity_death": "Die to", "entity_tame": "Tame",
                 "entity_breed": "Breed", "entity_approach": "Approach"}
        who = human_item(entity, graph) if entity else "entity"
        if obj.get("custom_name"):
            who = str(obj["custom_name"])
        label = "%s %s" % (verbs[t], qty(who))
    elif t == "visit_dimension":
        label = "Visit %s" % human_item(dim, graph)
    elif t == "visit_biome":
        label = "Visit %s" % human_item(biome, graph)
    elif t == "visit_structure":
        label = "Find %s" % human_item(struct, graph)
    elif t == "visit_position":
        label = "Reach the target location"
    elif t == "advancement":
        label = "Advancement: %s" % (adv or "?")
    elif t == "quest_complete":
        label = "Complete %s" % short_id(quest)
    elif t == "effect_added":
        label = "Gain effect %s" % human_item(obj.get("effect"), graph)
    elif t == "stat":
        label = "Stat: %s %s" % (stat or "?", fmt_count(amt) if amt else "")
    elif t == "read":
        label = "Read this quest"
    elif t == "unobtainable":
        label = "Unobtainable (special)"
    elif t in ("and", "or"):
        kids = obj.get("objectives") or obj.get("children") or []
        parts = [human_objective(k, graph) for k in kids]
        joiner = " AND " if t == "and" else " OR "
        label = "(%s)" % joiner.join(parts) if parts else t.upper()
    elif t == "not":
        inner = obj.get("objective") or {}
        label = "NOT " + human_objective(inner, graph)
    else:
        # generic fallback
        target = item or entity or dim or biome or struct or adv or stat or quest or ""
        label = t.replace("_", " ").title()
        if target:
            label += ": " + human_item(target, graph) if (":" in str(target) or t not in ("stat",)) else ": " + str(target)
        if amt and int(amt) != 1:
            label += " x%s" % fmt_count(amt)
    # prefer explicit name when it's informative (keep both if different?)
    if name and name.strip():
        # if name essentially matches, keep name; else show name
        return name.strip()
    return label or t

def human_reward(r, graph):
    if isinstance(r, str):
        return human_reward(parse_compact_reward(r), graph)
    if not isinstance(r, dict):
        return str(r)
    t = norm_type(r.get("type", "questlog:item")).split(":", 1)[1]
    name = r.get("name")
    if t == "item":
        it = r.get("item")
        count = r.get("count", 1)
        base = qty_item(it, count, graph)
        return name.strip() if name else base
    if t == "experience":
        amt = r.get("experience", r.get("amount", r.get("xp", "?")))
        levels = r.get("levels")
        unit = "levels" if levels else "XP"
        s = "%s %s" % (fmt_count(amt), unit)
        return name.strip() if name else s
    if t == "command":
        cmd = r.get("command", "")
        s = "Command: %s" % cmd
        return name.strip() if name else s
    if t == "loot_table":
        lt = r.get("loot_table", "?")
        s = "Loot table: %s" % lt
        return name.strip() if name else s
    if t == "choice":
        picks = r.get("pick_count", r.get("count", 1))
        choices = r.get("choices") or r.get("rewards") or []
        inner = [human_reward(c, graph) for c in choices]
        head = "Choose %s:" % picks
        return head + " " + " | ".join(inner)
    if t == "random":
        return human_random_reward(r, graph, name)
    return name.strip() if name else t.replace("_", " ").title()


def qty_item(item, count, graph):
    n = 1
    try:
        n = int(count)
    except Exception:
        pass
    label = human_item(item, graph) if isinstance(item, str) else str(item)
    return ("%s× %s" % (n, label)) if n != 1 else label


def human_random_reward(r, graph, name=None):
    entries = r.get("rewards") or r.get("entries") or []
    empty = r.get("empty_weight", 0) or 0
    total = 0.0
    norm_entries = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        w = e.get("weight", 1)
        try:
            w = float(w)
        except Exception:
            w = 1.0
        inner = e.get("reward") if isinstance(e.get("reward"), dict) else {k: v for k, v in e.items() if k != "weight"}
        # some formats nest as {weight, reward:{...}}; others flatten
        if "type" not in inner and isinstance(e.get("reward"), dict):
            inner = e["reward"]
        norm_entries.append((w, inner))
        total += w
    try:
        empty_w = float(empty)
    except Exception:
        empty_w = 0.0
    total += empty_w
    parts = []
    for w, inner in norm_entries:
        pct = ("%.0f%%" % (w * 100 / total)) if total > 0 else "?"
        parts.append("%s %s" % (pct, human_reward(inner, graph)))
    if empty_w > 0:
        pct = ("%.0f%%" % (empty_w * 100 / total)) if total > 0 else "?"
        parts.append("%s nothing" % pct)
    body = "; ".join(parts) if parts else "(empty)"
    prefix = (name.strip() + ": ") if name else "Random: "
    return prefix + body

OBJ_TYPES = {
    "item_obtain","item_craft","item_use","item_drop","item_equip",
    "block_mine","block_place","block_interact","trample",
    "entity_kill","entity_death","entity_tame","entity_breed","entity_approach",
    "visit_biome","visit_dimension","visit_structure","visit_position",
    "advancement","quest_complete","origin","effect_added","enchant","stat","read","unobtainable",
    "and","or","not",
}

def parse_compact_objective(s):
    """DEPRECATED: compact objective string from the legacy custom plan schema.

    Only reachable from `normalize_plan()` and from string objectives left in an
    old plan file. New plans use real Questlog objective objects.
    """
    if isinstance(s, dict):
        return s
    if not isinstance(s, str):
        return {"type": "questlog:item_obtain", "name": str(s)}
    raw = s.strip()
    if not raw:
        return {"type": "questlog:read", "name": "(empty)"}
    parts = raw.split()
    t = parts[0].lower()
    if t not in OBJ_TYPES:
        # maybe it's just a description; treat as named read/note
        return {"type": "questlog:read", "name": raw}
    obj = {"type": "questlog:" + t}
    rest = parts[1:]
    # extract count xN
    count = None
    kept = []
    for tok in rest:
        m = re.fullmatch(r'x(\d+)', tok, re.I)
        if m:
            count = int(m.group(1))
            continue
        kept.append(tok)
    # identify target token (has ':' or '#')
    target = None
    name_bits = []
    for tok in kept:
        if target is None and (":" in tok or tok.startswith("#")):
            target = tok
        else:
            name_bits.append(tok)
    if target:
        if t in ("entity_kill","entity_death","entity_tame","entity_breed","entity_approach"):
            obj["entity"] = target
        elif t in ("block_mine","block_place","block_interact","trample"):
            obj["block"] = target
        elif t == "visit_dimension":
            obj["dimension"] = target
        elif t == "visit_biome":
            obj["biome"] = target
        elif t == "visit_structure":
            obj["structure"] = target
        elif t == "advancement":
            obj["advancement"] = target
        elif t == "quest_complete":
            obj["quest"] = qid(target)
        elif t == "effect_added":
            obj["effect"] = target
        elif t == "stat":
            obj["stat"] = target
        else:
            obj["item"] = target
    if count is not None:
        obj["required_amount"] = count
    # leftover words become name only if no target was parsed into a meaningful field
    if name_bits and not target:
        obj["name"] = " ".join(name_bits)
    return obj


def parse_compact_reward(s):
    """DEPRECATED: compact reward string from the legacy custom plan schema."""
    if isinstance(s, dict):
        return s
    if not isinstance(s, str):
        return {"type": "questlog:item", "name": str(s)}
    raw = s.strip()
    if not raw:
        return {"type": "questlog:experience", "experience": 0, "name": "(empty)"}
    m = re.match(r'^(xp|experience|levels?)\s+(\d+)\s*$', raw, re.I)
    if m:
        return {"type": "questlog:experience", "experience": int(m.group(2)), "levels": m.group(1).lower().startswith("level")}
    parts = raw.split()
    head = parts[0].lower()
    if head == "command":
        return {"type": "questlog:command", "command": raw[len(parts[0]):].strip()}
    if head == "loot" or head == "loot_table":
        tgt = parts[1] if len(parts) > 1 else "?"
        return {"type": "questlog:loot_table", "loot_table": tgt}
    if head in ("item", "reward"):
        rest = parts[1:]
    elif ":" in head or head.startswith("#"):
        rest = parts
    else:
        # unknown keyword, treat as item-ish
        rest = parts
    count = 1
    kept = []
    for tok in rest:
        m = re.fullmatch(r'x(\d+)', tok, re.I)
        if m:
            count = int(m.group(1))
            continue
        kept.append(tok)
    target = None
    for tok in kept:
        if target is None and (":" in tok or tok.startswith("#")):
            target = tok
    if target:
        return {"type": "questlog:item", "item": target, "count": count}
    return {"type": "questlog:item", "name": raw}


def parse_prereq(p):
    """DEPRECATED: prereq from the legacy custom plan schema (ID string or object)."""
    if isinstance(p, dict):
        return p
    if not isinstance(p, str):
        return {"type": "questlog:quest_complete", "quest": str(p)}
    s = p.strip()
    if not s:
        return None
    # compact: "quest_complete foo:bar" or just "chapter/id"
    parts = s.split()
    if parts[0].lower() == "quest_complete" and len(parts) > 1:
        return {"type": "questlog:quest_complete", "quest": qid(parts[1])}
    # looks like an objective-ish compact string?
    if parts[0].lower() in OBJ_TYPES and parts[0].lower() != "quest_complete":
        return parse_compact_objective(s)
    # default: quest ref
    return {"type": "questlog:quest_complete", "quest": qid(s)}

def chapter_id_for(q):
    ch = q.get("chapter", "questlog:main")
    return qid(ch)


def load_graph(path):
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as e:
        print("warn: could not load graph %s: %s" % (path, e), file=sys.stderr)
        return None


def graph_items(graph):
    items = set()
    for ns, lst in (graph.get("items") or {}).items():
        items.update(lst)
    return items


def normalize_book(qdir):
    quests, chapters, broken = load_book_with_broken(qdir)
    # ensure chapter objects exist for chapters referenced by quests
    for q in quests.values():
        cid = chapter_id_for(q)
        chapters.setdefault(cid, {"name": short_id(cid).replace("_", " ").title(), "order": 999})
    # normalize broken into quest-like cards
    broken_cards = []
    for b in broken:
        bid = b.get("id", "unknown")
        broken_cards.append({
            "id": bid,
            "title": "Broken Quest (%s)" % short_id(bid),
            "chapter": "questlog:__broken__",
            "sort_order": 999999,
            "description": b.get("error", "Parse error"),
            "broken": True,
            "file": b.get("file", ""),
            "objectives": [], "rewards": [], "prerequisites": [],
        })
    return chapters, quests, broken_cards


def normalize_plan(plan_path):
    """DEPRECATED: read the legacy custom one-file plan schema.

    Kept read-only so an old local plan.json still previews. New plans are a
    real Questlog-shaped directory (chapters/*.json + quests/**/*.json) and go
    through normalize_book() like a live book.
    """
    data = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    pack_name = data.get("pack_name") or Path(plan_path).stem
    chapters = {}
    quests = {}
    broken = []
    for ch in data.get("chapters") or []:
        cid = qid(ch.get("id") or ch.get("name") or "chapter")
        chapters[cid] = {
            "name": ch.get("name") or short_id(cid).replace("_", " ").title(),
            "icon": ch.get("icon"),
            "order": ch.get("order", 0),
            "default_chapter": ch.get("default_chapter", False),
            "hidden": ch.get("hidden", False),
            "status": ch.get("status"),
        }
        for q in ch.get("quests") or []:
            qidv = qid(q.get("id") or (short_id(cid) + "/" + re.sub(r'[^a-z0-9]+', '_', (q.get("title") or "quest").lower()).strip('_')))
            # make id unique if collision
            base = qidv
            n = 2
            while qidv in quests:
                qidv = base + "_" + str(n); n += 1
            obj = [parse_compact_objective(x) for x in (q.get("objectives") or [])]
            rew = [parse_compact_reward(x) for x in (q.get("rewards") or [])]
            pre = [p for p in (parse_prereq(x) for x in (q.get("prereqs") or q.get("prerequisites") or [])) if p]
            quests[qidv] = {
                "title": q.get("title") or short_id(qidv),
                "description": q.get("notes") or q.get("description") or "",
                "icon": q.get("icon"),
                "chapter": cid,
                "sort_order": q.get("sort_order", 0),
                "prerequisites": pre,
                "objectives": obj,
                "rewards": rew,
                "hidden": q.get("hidden", False),
                "repeatable": q.get("repeatable", False),
                "global": q.get("global", False),
                "include_in_main": q.get("include_in_main", False),
                "status": q.get("status"),
                "_plan": True,
            }
    return pack_name, chapters, quests, broken

def item_icon_url(item_id, online_icons):
    if not online_icons or not isinstance(item_id, str):
        return None
    if not item_id.startswith("minecraft:"):
        return None
    name = item_id.split(":", 1)[1]
    # Minecraft Wiki invicon naming: Invicon_<Name>.png (underscores kept, capitalized words)
    # Best-effort; onerror falls back to chip.
    wiki = "_".join(w.capitalize() for w in name.split("_"))
    return "https://minecraft.wiki/images/Invicon_%s.png" % wiki


def icon_for(icon, graph, online_icons):
    item = None
    if isinstance(icon, str):
        item = icon
    elif isinstance(icon, dict):
        item = icon.get("item") or icon.get("id")
        tex = icon.get("texture")
        if not item and tex:
            return {"kind": "texture", "label": tex.rsplit("/", 1)[-1][:2].upper(), "url": None, "item": None}
    if isinstance(item, str):
        label = human_item(item, graph)
        initials = "".join(w[0] for w in re.split(r'[\s_]+', label) if w)[:2].upper() or "?"
        return {"kind": "item", "item": item, "label": label, "initials": initials,
                "url": item_icon_url(item, online_icons)}
    return {"kind": "none", "item": None, "label": "", "initials": "?", "url": None}


def collect_item_ids(obj):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "item" and isinstance(v, str) and (":" in v or v.startswith("#")):
                out.append(v)
            else:
                out.extend(collect_item_ids(v))
    elif isinstance(obj, list):
        for x in obj:
            out.extend(collect_item_ids(x))
    return out


def unknown_items(quest, known_items):
    if not known_items:
        return []
    bad = []
    for it in collect_item_ids(quest.get("objectives")) + collect_item_ids(quest.get("rewards")) + collect_item_ids(quest.get("prerequisites")):
        if it.startswith("#"):
            continue
        if it not in known_items:
            bad.append(it)
    return sorted(set(bad))

def prereq_quest_ids(q, known_ids):
    out = []
    for p in q.get("prerequisites") or []:
        if isinstance(p, dict):
            if norm_type(p.get("type", "")).endswith(":quest_complete"):
                t = p.get("quest")
                if isinstance(t, str):
                    out.append(qid(t))
            # nested logic groups may contain quest_complete
            for k in ("objectives", "children"):
                for c in p.get(k) or []:
                    if isinstance(c, dict) and norm_type(c.get("type", "")).endswith(":quest_complete"):
                        t = c.get("quest")
                        if isinstance(t, str):
                            out.append(qid(t))
            if isinstance(p.get("objective"), dict):
                c = p["objective"]
                if norm_type(c.get("type", "")).endswith(":quest_complete"):
                    t = c.get("quest")
                    if isinstance(t, str):
                        out.append(qid(t))
    # keep only known refs but also preserve unknown for display? we'll mark unknown separately
    return out


def compute_depths(quests):
    # depth = 0 for quests with no known quest prereqs, else 1+max(depth of prereqs)
    known = set(quests.keys())
    prereqs = {qid: [p for p in prereq_quest_ids(q, known) if p in known] for qid, q in quests.items()}
    depth = {}
    visiting = set()

    def dfs(n):
        if n in depth:
            return depth[n]
        if n in visiting:
            return 0  # cycle
        visiting.add(n)
        ps = prereqs.get(n, [])
        d = 0 if not ps else 1 + max(dfs(p) for p in ps)
        visiting.remove(n)
        depth[n] = d
        return d

    for qid in quests:
        dfs(qid)
    # cycle detection
    cycles = set()
    for n in quests:
        # detect if in a cycle by walking
        seen = {}
        cur = n
        stack = []
        # simple: mark nodes whose DFS saw back-edge via visiting; easier: run color DFS
    color = {}
    def has_cycle(n):
        color[n] = 1
        for p in prereqs.get(n, []):
            if color.get(p, 0) == 1:
                cycles.add(n); cycles.add(p); return True
            if color.get(p, 0) == 0 and has_cycle(p):
                cycles.add(n); return True
        color[n] = 2
        return False
    for qid in quests:
        if color.get(qid, 0) == 0:
            has_cycle(qid)
    # dependents
    dependents = {qid: [] for qid in quests}
    for qid, ps in prereqs.items():
        for p in ps:
            dependents.setdefault(p, []).append(qid)
    return prereqs, depth, cycles, dependents

def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def slug(s):
    return re.sub(r'[^a-zA-Z0-9_-]+', '-', str(s)).strip('-') or 'q'


def anchor(qid):
    return "q-" + slug(short_id(qid))


def render_icon(icon, graph, online_icons, size=28):
    info = icon_for(icon, graph, online_icons)
    initials = esc(info.get("initials") or "?")
    label = esc(info.get("label") or "")
    url = info.get("url")
    item = info.get("item") or ""
    # color from hash
    hue = (sum(ord(c) for c in (item or label)) * 37) % 360
    style = f"background:hsl({hue} 35% 82%);color:hsl({hue} 35% 25%);"
    img = ""
    if url:
        img = ('<img src="%s" alt="%s" loading="lazy" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'flex\'">'
               '<span class="icon-fallback" style="display:none">%s</span>') % (esc(url), label, initials)
        return '<span class="icon" style="%s" title="%s">%s</span>' % (style, label, img)
    return '<span class="icon" style="%s" title="%s"><span class="icon-fallback">%s</span></span>' % (style, label, initials)


def badge(text, kind=""):
    return '<span class="badge %s">%s</span>' % (esc(kind), esc(text))


# Optional plan-progress key on real quest/chapter files: planned -> written ->
# validated -> tested. The game ignores unknown keys; this preview surfaces them.
STATUS_ORDER = ("planned", "written", "validated", "tested")
STATUS_CLASS = {"planned": "muted", "written": "warn", "validated": "good", "tested": "strong"}


def status_of(obj):
    """Return the normalized `status` value of a quest/chapter, or None."""
    if not isinstance(obj, dict):
        return None
    s = obj.get("status")
    if not isinstance(s, str):
        return None
    s = s.strip().lower()
    return s or None


def status_badge(obj):
    """Badge HTML for the optional `status` key; "" when absent."""
    s = status_of(obj)
    if not s:
        return ""
    return badge(s, STATUS_CLASS.get(s, "muted"))


def render_reward(r, graph):
    # handle choice/random with structure
    if isinstance(r, dict):
        t = norm_type(r.get("type", "questlog:item")).split(":", 1)[1]
        if t == "choice":
            picks = r.get("pick_count", r.get("count", 1))
            choices = r.get("choices") or r.get("rewards") or []
            inner = "".join('<li>%s</li>' % render_reward(c, graph) for c in choices)
            return '<div class="reward choice"><span class="reward-kind">Choose %s</span><ul class="choice-list">%s</ul></div>' % (esc(str(picks)), inner)
        if t == "random":
            entries = r.get("rewards") or r.get("entries") or []
            empty = r.get("empty_weight", 0) or 0
            rows = []
            total = 0.0
            norm_entries = []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                w = e.get("weight", 1)
                try: w = float(w)
                except Exception: w = 1.0
                inner = e.get("reward") if isinstance(e.get("reward"), dict) else {k:v for k,v in e.items() if k != "weight"}
                if "type" not in inner and isinstance(e.get("reward"), dict):
                    inner = e["reward"]
                norm_entries.append((w, inner)); total += w
            try: ew = float(empty)
            except Exception: ew = 0.0
            total += ew
            for w, inner in norm_entries:
                pct = ("%.0f%%" % (w*100/total)) if total>0 else "?"
                rows.append('<li><span class="odds">%s</span> %s</li>' % (esc(pct), render_reward(inner, graph)))
            if ew > 0:
                pct = ("%.0f%%" % (ew*100/total)) if total>0 else "?"
                rows.append('<li class="empty-roll"><span class="odds">%s</span> nothing</li>' % esc(pct))
            return '<div class="reward random"><span class="reward-kind">Random roll</span><ul class="choice-list">%s</ul></div>' % "".join(rows)
        # item icon inline
        if t == "item" and isinstance(r.get("item"), str):
            it = r["item"]
            return '<span class="reward item">%s <span class="rtext">%s</span></span>' % (render_icon(it, graph, False, 18), esc(human_reward(r, graph)))
    return '<span class="reward"><span class="rtext">%s</span></span>' % esc(human_reward(r, graph))

def render_quest_card(qid, q, graph, known_items, online_icons, prereqs, depth, cycles, dependents, all_quests):
    cid = chapter_id_for(q)
    title = q.get("title") or short_id(qid)
    desc = q.get("description") or ""
    icon = q.get("icon")
    sort_order = q.get("sort_order", 0)
    objs = q.get("objectives") or []
    rews = q.get("rewards") or []
    pres = prereqs.get(qid, [])
    deps = dependents.get(qid, [])
    d = depth.get(qid, 0)
    broken = q.get("broken")
    unknown = unknown_items(q, known_items)

    badges = []
    if broken: badges.append(badge("BROKEN", "bad"))
    sb = status_badge(q)
    if sb: badges.append(sb)
    if q.get("hidden"): badges.append(badge("hidden", "muted"))
    if q.get("repeatable"): badges.append(badge("repeatable", "good"))
    if q.get("global"): badges.append(badge("global", "warn"))
    if q.get("include_in_main"): badges.append(badge("include_in_main", "muted"))
    if qid in cycles: badges.append(badge("cycle", "bad"))
    if unknown: badges.append(badge("%d unknown id" % len(unknown), "bad"))

    # prereq chips
    pre_chips = []
    for p in pres:
        label = (all_quests.get(p) or {}).get("title") or short_id(p)
        pre_chips.append('<a class="chip prereq" href="#%s" data-target="%s" title="%s">← %s</a>' % (esc(anchor(p)), esc(anchor(p)), esc(p), esc(label)))
    # show non-quest prereqs too
    for p in q.get("prerequisites") or []:
        if isinstance(p, dict) and not norm_type(p.get("type", "")).endswith(":quest_complete"):
            pre_chips.append('<span class="chip prereq obj">%s</span>' % esc(human_objective(p, graph)))

    dep_chips = []
    for dep in deps:
        label = (all_quests.get(dep) or {}).get("title") or short_id(dep)
        dep_chips.append('<a class="chip dep" href="#%s" data-target="%s" title="%s">%s →</a>' % (esc(anchor(dep)), esc(anchor(dep)), esc(dep), esc(label)))

    obj_html = "".join('<li>%s</li>' % esc(human_objective(o, graph)) for o in objs) or '<li class="muted">(no objectives)</li>'
    rew_html = "".join('<li class="rew-li">%s</li>' % render_reward(r, graph) for r in rews) or '<li class="muted">(no rewards)</li>'

    warn_html = ""
    if unknown:
        warn_html = '<div class="unknown-ids">Unknown IDs: %s</div>' % ", ".join('<code>%s</code>' % esc(u) for u in unknown)

    desc_html = ""
    if desc:
        # very small markdown-ish: links and newlines
        dtext = esc(desc)
        dtext = re.sub(r'\[([^\]]+)\]\(quest:([^)]+)\)', lambda m: '<a class="qlink" href="#%s">%s</a>' % (esc(anchor(m.group(2))), esc(m.group(1))), dtext)
        dtext = dtext.replace("\n", "<br>")
        desc_html = '<div class="desc">%s</div>' % dtext

    file_html = ('<div class="file muted">%s</div>' % esc(q.get("file"))) if q.get("file") else ""
    indent = min(d, 8)
    return '''
    <article class="quest-card %s depth-%d" id="%s" data-qid="%s" data-depth="%d" style="--indent:%d">
      <div class="card-head">
        <div class="card-icon">%s</div>
        <div class="card-title">
          <div class="title-row">
            <h3>%s</h3>
            <span class="sort">#%s</span>
          </div>
          <div class="qid">%s</div>
          <div class="badges">%s</div>
        </div>
      </div>
      %s
      %s
      <div class="cols">
        <div class="col">
          <h4>Objectives</h4>
          <ul class="obj-list">%s</ul>
        </div>
        <div class="col">
          <h4>Rewards</h4>
          <ul class="rew-list">%s</ul>
        </div>
      </div>
      <div class="links-row">
        <div class="links"><span class="links-label">Prereqs</span> %s</div>
        <div class="links"><span class="links-label">Unlocks</span> %s</div>
      </div>
      %s
      %s
    </article>''' % (
        "broken" if broken else "",
        indent,
        esc(anchor(qid)),
        esc(qid),
        d,
        indent,
        render_icon(icon, graph, online_icons),
        esc(title),
        esc(str(sort_order)),
        esc(qid),
        " ".join(badges),
        desc_html,
        warn_html,
        obj_html,
        rew_html,
        "".join(pre_chips) if pre_chips else '<span class="muted">entry / none</span>',
        "".join(dep_chips) if dep_chips else '<span class="muted">—</span>',
        file_html,
        "",
    )


def render_table_row(qid, q, graph, prereqs, depth, cycles, all_quests):
    title = q.get("title") or short_id(qid)
    objs = q.get("objectives") or []
    rews = q.get("rewards") or []
    pres = prereqs.get(qid, [])
    d = depth.get(qid, 0)
    pre = ", ".join(short_id(p) for p in pres) or "—"
    obj_s = "; ".join(human_objective(o, graph) for o in objs) or "(none)"
    rew_s = "; ".join(human_reward(r, graph) for r in rews) or "(none)"
    flags = []
    if q.get("broken"): flags.append("BROKEN")
    if q.get("repeatable"): flags.append("repeat")
    if q.get("global"): flags.append("global")
    if q.get("hidden"): flags.append("hidden")
    if qid in cycles: flags.append("CYCLE")
    indent = "&nbsp;&nbsp;" * min(d, 8)
    mark = "↳ " if d > 0 else ""
    return '<tr class="%s"><td class="num">%s</td><td class="t-title"><a href="#%s">%s%s%s</a> <span class="muted">%s</span>%s</td><td>%s</td><td>%s</td><td class="muted">%s</td></tr>' % (
        "broken" if q.get("broken") else ("cycle" if qid in cycles else ""),
        esc(str(q.get("sort_order", 0))),
        esc(anchor(qid)),
        indent, esc(mark), esc(title),
        esc(" ".join("[%s]"%f for f in flags)),
        status_badge(q),
        esc(obj_s), esc(rew_s), esc(pre),
    )

CSS = r'''
:root{
  --paper:#f6f0df; --paper2:#efe6cf; --ink:#3b2a1a; --muted:#7a6a56;
  --line:#d8c9a8; --accent:#8b5a2b; --accent2:#b07a3c; --good:#3f7a4a; --bad:#b44a3a; --warn:#a06a12;
  --card:#fffaf0; --chip:#efe3c8;
}
*{box-sizing:border-box}
body{margin:0;font-family:Georgia,"Iowan Old Style","Palatino Linotype","Book Antiqua",serif;background:linear-gradient(180deg,#efe6cf,#e7dcc0);color:var(--ink);}
.wrap{max-width:1280px;margin:0 auto;padding:24px 18px 60px;}
header.hero{background:radial-gradient(ellipse at top,#fffaf2,#f1e4c6);border:1px solid var(--line);border-radius:14px;padding:22px 24px;box-shadow:0 4px 18px rgba(60,40,20,.08);margin-bottom:18px;}
header.hero h1{margin:0 0 6px;font-size:30px;letter-spacing:.3px;}
header.hero .sub{color:var(--muted);font-size:14px}
.stats{display:flex;gap:14px;flex-wrap:wrap;margin-top:12px}
.stat{background:var(--paper2);border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:13px;color:var(--muted)}
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:14px 0 10px}
button, .btn{font:inherit;color:var(--ink);background:var(--paper2);border:1px solid var(--line);border-radius:8px;padding:7px 12px;cursor:pointer}
button:hover,.btn:hover{background:#f9f2df}
.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 16px}
.tab{padding:9px 14px;border-radius:10px;border:1px solid var(--line);background:#efe5cb;color:var(--muted);cursor:pointer;font-size:14px}
.tab.active{background:#fffaf0;color:var(--ink);border-color:#caa87a;box-shadow:0 2px 6px rgba(60,40,20,.06)}
.tab .count{opacity:.75;font-size:12px;margin-left:6px}
.chapter{display:none}
.chapter.active{display:block}
.chapter-head{display:flex;align-items:flex-end;justify-content:space-between;gap:12px;margin:6px 0 12px}
.chapter-head h2{margin:0;font-size:24px}
.view-toggle{display:flex;gap:6px}
.view-toggle button.active{background:#fffaf0;border-color:#caa87a}
.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px;background:#fffaf2;margin-bottom:18px}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{padding:9px 10px;border-bottom:1px solid #eadfca;vertical-align:top;text-align:left}
th{background:#f3e8cd;color:var(--muted);font-weight:600;position:sticky;top:0}
tr:hover td{background:#fff7e6}
tr.broken td{background:#fdecea;color:#8a2f24}
tr.cycle td{background:#fff1ef}
td.num{width:52px;color:var(--muted)}
.cards{display:flex;flex-direction:column;gap:12px}
.quest-card{background:var(--card);border:1px solid var(--line);border-left:6px solid #d2b98e;border-radius:12px;padding:14px 16px;box-shadow:0 2px 8px rgba(60,40,20,.05);margin-left:calc(var(--indent,0) * 18px);}
.quest-card.broken{border-left-color:var(--bad);background:#fff6f4}
.quest-card:target,.quest-card.hl{outline:2px solid #d39a52;box-shadow:0 0 0 4px rgba(211,154,82,.15)}
.card-head{display:flex;gap:12px;align-items:flex-start}
.icon{width:36px;height:36px;border-radius:8px;border:1px solid #d8c9a8;display:inline-flex;align-items:center;justify-content:center;overflow:hidden;flex:0 0 36px;font-size:13px;font-weight:700}
.icon img{width:32px;height:32px;image-rendering:pixelated;display:block}
.icon-fallback{display:flex;align-items:center;justify-content:center;width:100%;height:100%}
.title-row{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.title-row h3{margin:0;font-size:20px}
.sort{color:var(--muted);font-size:13px}
.qid{color:var(--muted);font-size:12px;margin-top:2px;font-family:ui-monospace,"SF Mono",Menlo,monospace}
.badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.badge{font-size:11px;padding:2px 8px;border-radius:999px;border:1px solid #d9caa8;background:#f3ead5;color:var(--muted);text-transform:uppercase;letter-spacing:.3px}
.badge.good{background:#e8f2e8;color:#2f6a3e;border-color:#bfd7bf}
.badge.bad{background:#fde9e6;color:#a33a2f;border-color:#f0c9c3}
.badge.warn{background:#fbf0d8;color:#8a5a12;border-color:#ecdba8}
.badge.muted{background:#f4eee0}
.badge.strong{background:#d6e9d6;color:#1d512f;border-color:#a8c9a8;font-weight:700}
.desc{margin:10px 0 4px;line-height:1.5;font-size:14px}
.unknown-ids{margin:8px 0;padding:8px 10px;background:#fde9e6;border:1px solid #f0c9c3;border-radius:8px;color:#8a2f24;font-size:13px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:10px}
@media (max-width:800px){.cols{grid-template-columns:1fr}.quest-card{margin-left:0}}
.col h4{margin:0 0 6px;font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:.4px}
.obj-list,.rew-list,.choice-list{margin:0;padding-left:18px;line-height:1.55;font-size:14px}
.rew-list{list-style:none;padding-left:0}
.rew-li{margin:4px 0}
.reward .icon{width:20px;height:20px;vertical-align:middle;margin-right:6px;border-radius:4px;font-size:9px}
.reward .icon img{width:18px;height:18px}
.reward-kind{font-weight:700;color:var(--accent);margin-right:6px}
.odds{display:inline-block;min-width:34px;color:var(--accent);font-weight:700}
.empty-roll{color:var(--muted)}
.links-row{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:12px;padding-top:10px;border-top:1px dashed #dccfae}
@media (max-width:800px){.links-row{grid-template-columns:1fr}}
.links{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:13px}
.links-label{color:var(--muted);font-size:12px;text-transform:uppercase;margin-right:4px}
.chip{display:inline-block;padding:3px 8px;border-radius:999px;background:var(--chip);border:1px solid #dccfae;color:var(--ink);text-decoration:none;font-size:12px}
.chip:hover{background:#fbf2dd}
.chip.dep{background:#eef3ea;border-color:#ccd9c2}
.muted{color:var(--muted)}
code{background:#f3ead7;padding:1px 4px;border-radius:4px;font-size:12px}
.footer{margin-top:28px;color:var(--muted);font-size:12px;text-align:center}
a.qlink{color:var(--accent)}
'''
JS = r'''
function showChapter(id, btn){
  document.querySelectorAll('.chapter').forEach(el=>el.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(el=>el.classList.remove('active'));
  const el=document.getElementById('chapter-'+id); if(el) el.classList.add('active');
  if(btn) btn.classList.add('active');
  try{history.replaceState(null,'','#chapter-'+id);}catch(e){}
}
function toggleView(ch, view){
  const root=document.getElementById('chapter-'+ch); if(!root) return;
  root.querySelectorAll('.view-cards,.view-table').forEach(el=>el.style.display='none');
  root.querySelectorAll('.view-toggle button').forEach(el=>el.classList.remove('active'));
  root.querySelector('.view-'+view).style.display='block';
  root.querySelector('.view-toggle button[data-view="'+view+'"]').classList.add('active');
}
function hl(targetId){
  document.querySelectorAll('.quest-card.hl').forEach(el=>el.classList.remove('hl'));
  const el=document.getElementById(targetId); if(!el) return;
  // switch to its chapter
  const ch=el.closest('.chapter');
  if(ch){ const id=ch.id.replace('chapter-',''); const btn=document.querySelector('.tab[data-ch="'+CSS.escape(id)+'"]');
    document.querySelectorAll('.chapter').forEach(x=>x.classList.remove('active'));
    document.querySelectorAll('.tab').forEach(x=>x.classList.remove('active'));
    ch.classList.add('active'); if(btn) btn.classList.add('active');
  }
  el.classList.add('hl'); el.scrollIntoView({block:'center',behavior:'smooth'});
}
document.addEventListener('click',e=>{
  const a=e.target.closest('a[data-target]'); if(!a) return;
  const id=a.getAttribute('data-target'); const el=document.getElementById(id);
  if(el){ e.preventDefault(); hl(id); history.replaceState(null,'','#'+id); }
});
window.addEventListener('load',()=>{
  const h=location.hash.replace('#','');
  if(h.startsWith('chapter-')){
    const id=h.slice('chapter-'.length); const btn=document.querySelector('.tab[data-ch="'+CSS.escape(id)+'"]'); if(btn) showChapter(id,btn);
  } else if(h.startsWith('q-')){
    const el=document.getElementById(h); if(el){ const ch=el.closest('.chapter'); if(ch){ const id=ch.id.replace('chapter-',''); const btn=document.querySelector('.tab[data-ch="'+CSS.escape(id)+'"]'); if(btn) showChapter(id,btn);} el.classList.add('hl'); setTimeout(()=>el.scrollIntoView({block:'center'}),50); }
  }
});
'''

def render_page(title, subtitle, chapters, quests, broken_cards, graph, online_icons, mode_label):
    known_items = graph_items(graph) if graph else set()
    all_quests = dict(quests)
    # add broken cards as pseudo-quests for display
    for b in broken_cards:
        all_quests[b["id"]] = b

    prereqs, depth, cycles, dependents = compute_depths(all_quests)

    # order chapters
    def ch_key(item):
        cid, c = item
        return (0 if c.get("default_chapter") else 1, c.get("order", 999), (c.get("name") or cid).lower())
    ordered = sorted(chapters.items(), key=ch_key)

    # group quests by chapter
    by_ch = {cid: [] for cid, _ in ordered}
    for b in broken_cards:
        by_ch.setdefault("questlog:__broken__", [])
    for qid, q in all_quests.items():
        cid = chapter_id_for(q)
        by_ch.setdefault(cid, []).append(qid)
    # ensure broken chapter exists/at end if any
    if broken_cards:
        ordered.append(("questlog:__broken__", {"name": "Broken / Parse Errors", "order": 99999}))
    # sort quests
    for cid in by_ch:
        by_ch[cid].sort(key=lambda qid: ((all_quests[qid].get("sort_order", 0)), (all_quests[qid].get("title") or qid).lower()))

    total_q = len([q for q in quests.keys()])
    total_obj = sum(len((q.get("objectives") or [])) for q in quests.values())
    total_rew = sum(len((q.get("rewards") or [])) for q in quests.values())
    status_counts = {}
    for q in quests.values():
        s = status_of(q)
        if s:
            status_counts[s] = status_counts.get(s, 0) + 1

    tabs = []
    sections = []
    first = True
    for cid, ch in ordered:
        members = by_ch.get(cid, [])
        if not members and cid != "questlog:__broken__":
            # show empty chapters too? yes, useful
            pass
        ch_name = ch.get("name") or short_id(cid)
        ch_slug = slug(short_id(cid))
        ch_status = status_badge(ch)
        active = "active" if first else ""
        tabs.append('<button class="tab %s" data-ch="%s" onclick="showChapter(\'%s\', this)">%s<span class="count">%d</span></button>' % (
            active, esc(ch_slug), esc(ch_slug), esc(ch_name), len(members)))
        # cards and table
        cards = []
        rows = []
        for qid in members:
            q = all_quests[qid]
            cards.append(render_quest_card(qid, q, graph, known_items, online_icons, prereqs, depth, cycles, dependents, all_quests))
            rows.append(render_table_row(qid, q, graph, prereqs, depth, cycles, all_quests))
        table = '''<div class="table-wrap"><table>
          <thead><tr><th>#</th><th>Quest</th><th>Objectives</th><th>Rewards</th><th>Prereqs</th></tr></thead>
          <tbody>%s</tbody></table></div>''' % ("".join(rows) or '<tr><td colspan="5" class="muted">No quests</td></tr>')
        cards_html = '<div class="cards">%s</div>' % ("".join(cards) or '<p class="muted">No quests in this chapter.</p>')
        sections.append('''
        <section class="chapter %s" id="chapter-%s">
          <div class="chapter-head">
            <h2>%s %s</h2>
            <div class="view-toggle">
              <button class="active" data-view="cards" onclick="toggleView('%s','cards')">Cards</button>
              <button data-view="table" onclick="toggleView('%s','table')">Table</button>
            </div>
          </div>
          <div class="view-cards">%s</div>
          <div class="view-table" style="display:none">%s</div>
        </section>''' % (active, esc(ch_slug), esc(ch_name), ch_status, esc(ch_slug), esc(ch_slug), cards_html, table))
        first = False

    stats = [
        "%d chapter(s)" % len([c for c,_ in ordered if c != "questlog:__broken__"]),
        "%d quest(s)" % total_q,
        "%d objective(s)" % total_obj,
        "%d reward(s)" % total_rew,
    ]
    if broken_cards:
        stats.append("%d broken" % len(broken_cards))
    if cycles:
        stats.append("%d in cycle" % len(cycles))
    if graph:
        src = graph.get("source") or "jar"
        stats.append("graph: %d items (%s%s)" % (len(known_items), src,
                                                  ", partial" if graph.get("partial") or src != "jei" else ""))
    for s in STATUS_ORDER + tuple(sorted(set(status_counts) - set(STATUS_ORDER))):
        if status_counts.get(s):
            stats.append("%d %s" % (status_counts[s], s))
    stats_html = "".join('<span class="stat">%s</span>' % esc(s) for s in stats)

    return '''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<style>%s</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <h1>%s</h1>
    <div class="sub">%s</div>
    <div class="stats">%s</div>
    <div class="toolbar">
      <span class="muted">Mode: %s</span>
      <span class="muted">· Click a prereq/unlock chip to jump. Cards show chain depth by indent.</span>
    </div>
  </header>
  <nav class="tabs">%s</nav>
  %s
  <div class="footer">Rendered by qg-questlog/scripts/render_book.py · self-contained preview (no live game data)</div>
</div>
<script>%s</script>
</body>
</html>''' % (
        esc(title), CSS, esc(title), esc(subtitle), stats_html, esc(mode_label), "".join(tabs), "".join(sections), JS
    )

def detect_mode(target):
    """Classify a single JSON file target.

    "plan" only for the DEPRECATED custom plan schema: a top-level `chapters`
    list whose entries carry a `quests` list. Anything else is a real quest or
    chapter definition ("json"), which main() rejects with a clear message
    instead of mis-parsing it as a compact plan.
    """
    p = Path(target)
    if not (p.is_file() and p.suffix.lower() == ".json"):
        return "book"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return "json"
    if isinstance(data, dict) and isinstance(data.get("chapters"), list):
        if any(isinstance(c, dict) and isinstance(c.get("quests"), list) for c in data["chapters"]):
            return "plan"
    return "json"


def is_plan_dir(qdir):
    """True when qdir is a draft plan dir, False for a config/questlog book.

    A plan has the same on-disk shape as a book; where it lives is the
    difference: under quests/questlog/ (committed) or any directory holding
    chapters/ and/or quests/ that is not itself a questlog dir.
    """
    p = Path(qdir)
    try:
        parts = p.resolve().parts
    except Exception:  # pragma: no cover
        parts = p.parts
    for i in range(len(parts) - 1):
        if parts[i] == "quests" and parts[i + 1] in ("questlog", "plans", ".work"):
            return True
    return p.name != "questlog" and ((p / "quests").is_dir() or (p / "chapters").is_dir())


def default_output(qdir, plan):
    """Default HTML path: never inside a committed plan dir."""
    p = Path(qdir)
    try:
        parts = p.resolve().parts
    except Exception:  # pragma: no cover
        parts = p.parts
    if not plan:
        # a book inside packs/<id>/ (packwiz pack.toml or Riven riven.json, e.g.
        # overrides/common/config/questlog) must not get its preview written into the pack
        for i in range(len(parts) - 1):
            if parts[i] == "packs" and any((Path(*parts[: i + 2]) / m).is_file() for m in ("pack.toml", "riven.json")):
                return Path(*parts[:i]) / "quests" / ".work" / parts[i + 1] / "book_preview.html"
        return p / "book_preview.html"
    for i in range(len(parts) - 2):
        if parts[i] == "quests" and parts[i + 1] in ("questlog", "plans"):
            root = Path(*parts[:i]) if i else Path(".")
            return root / "quests" / ".work" / parts[i + 2] / "plan_preview.html"
    return p / "plan_preview.html"


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Render a Questlog quest book or a draft plan dir as a self-contained HTML page.",
        epilog="Examples: python3 render_book.py quests/questlog/<pack>/ -o "
               "quests/.work/<pack>/plan_preview.html --graph "
               "quests/.work/<pack>/quest_graph.json  |  python3 render_book.py "
               "<pack>/config/questlog -o quests/.work/<pack>/book_preview.html "
               "--no-online-icons",
    )
    ap.add_argument("target",
                    help="Plan dir (real Questlog JSON: chapters/ + quests/, e.g. "
                         "quests/questlog/<pack>/), an instance/minecraft/config dir "
                         "containing questlog/, or a deprecated custom plan JSON file")
    ap.add_argument("-o", "--out", default=None,
                    help="Output HTML path (default: quests/.work/<pack>/plan_preview.html "
                         "for a plan dir under quests/questlog/, <dir>/plan_preview.html for "
                         "other plan dirs, <questlog>/book_preview.html for a book)")
    ap.add_argument("--graph", default=None, help="quest_graph.json for display names / unknown-ID warnings")
    ap.add_argument("--online-icons", action=argparse.BooleanOptionalAction, default=True,
                    help="Lazy-load vanilla item icons from minecraft.wiki (default: on; use --no-online-icons for fully offline)")
    args = ap.parse_args(argv)

    target = Path(args.target)
    graph = load_graph(args.graph)

    if target.is_file() and target.suffix.lower() == ".json" and detect_mode(target) == "plan":
        # DEPRECATED custom one-file plan schema (read-only leftover support).
        try:
            pack_name, chapters, quests, broken = normalize_plan(target)
        except Exception as e:
            print("error: failed to read plan %s: %s" % (target, e), file=sys.stderr)
            return 2
        print("warning: the custom plan JSON schema is deprecated; plans are now a "
              "directory of real Questlog files (chapters/ + quests/)", file=sys.stderr)
        title = "%s — Quest Plan" % pack_name
        subtitle = "Draft plan preview (legacy custom plan JSON). Confirm structure before bulk-writing quest JSON."
        out = Path(args.out) if args.out else target.with_suffix(".html")
        mode = "plan (legacy json)"
    else:
        if target.is_file():
            print("error: %s is a single quest/chapter JSON file, not a plan. Pass its "
                  "directory (a plan dir like quests/questlog/<pack>/ or a config/questlog "
                  "book) so the whole book renders." % target, file=sys.stderr)
            return 2
        qdir = find_questlog_dir(target)
        if not qdir:
            print("error: no questlog/ book or plan dir (chapters/ + quests/) found under %r"
                  % str(target), file=sys.stderr)
            return 2
        plan = is_plan_dir(qdir)
        chapters, quests, broken = normalize_book(qdir)
        if plan:
            title = "%s — Quest Plan" % (qdir.name or "Quest")
            subtitle = ("Draft plan preview rendered from %s. Confirm structure before "
                        "bulk-writing quest JSON; status badges show plan progress." % qdir)
            mode = "plan (draft)"
        else:
            book_name = None
            for c in chapters.values():
                if c.get("default_chapter") and c.get("name"):
                    book_name = c["name"]
                    break
            title = (book_name or "Quest Book") + " — Quest Book Preview"
            subtitle = "Rendered from %s. Review before /ql reload." % qdir
            mode = "book"
        out = Path(args.out) if args.out else default_output(qdir, plan)

    page = render_page(title, subtitle, chapters, quests, broken, graph, args.online_icons, mode)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print("wrote %s (%d chapters, %d quests)" % (out, len(chapters), len(quests)))
    if broken:
        print("warning: %d broken quest/chapter file(s) rendered as broken cards" % len(broken), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
